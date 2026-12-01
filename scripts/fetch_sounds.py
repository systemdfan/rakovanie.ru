#!/usr/bin/env python3
"""Качает архивы звуков с яндекс.диска по ссылкам из _original/downloads.json.

    python scripts/fetch_sounds.py meta              # только метаданные: что это и сколько весит
    python scripts/fetch_sounds.py get               # качать; прерванный файл продолжается дальше
    python scripts/fetch_sounds.py get --budget 600  # качать не дольше 10 минут за запуск
    python scripts/fetch_sounds.py get --bwlimit 200000   # не быстрее 200 КБ/с
    python scripts/fetch_sounds.py check             # проверить размеры и md5 скачанного
    python scripts/fetch_sounds.py report            # сводка: скачано / недокатано / мертво

Как это работает:
  * публичные ссылки yadi.sk читаются через cloud-api.yandex.net без авторизации;
  * сначала берётся метаданный файла (имя, размер, md5) и кладётся в состояние, поэтому
    повторные запуски не дёргают яндекс лишний раз;
  * файл пишется в .part и при обрыве продолжается по Range — можно выключать хоть когда;
  * на 429/5xx пауза растёт, «мёртвые» ссылки (404/410) больше не пробуем;
  * состояние в _original/sounds-state.json, архивы в sounds/<страница>/<имя>.

rclone тут не участвует: webdav-бэкенд яндекса публичных ссылок не видит, а забирали бы
мы шары на свой диск — съели бы чужую квоту. rclone пригодится, если анонимный api начнёт
резать запросы: тогда расшаренные папки копируются на диск и качаются
`rclone copy yandisk:... sounds --transfers 1 --bwlimit 500k` (он умеет докачиваться сам).
"""
import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

LIST = Path("_original/downloads.json")
STATE = Path("_original/sounds-state.json")
DATA = Path("data/sounds.yml")     # результат режима links: что уже лежит в sounds/
ROOT = Path("sounds")
API = "https://cloud-api.yandex.net/v1/disk/public/resources"
UA = "Mozilla/5.0 (compatible; rakovanie-import/1.0)"
CHUNK = 256 * 1024
PAGE = 200             # сколько записей папки за один запрос ( api ограничивает )

state = {}
started = time.time()


def log(msg):
    print(msg, flush=True)


def over_budget(args):
    return args.budget and time.time() - started > args.budget


# ---------------------------------------------------------------- api яндекс.диска


def request(url, params=None, timeout=60):
    """Запрос к api. Возвращает (json|None, причина ошибки)."""
    if params:
        url += "?" + urllib.parse.urlencode(params)
    delay = 2.0
    for _ in range(5):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8")), None
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return None, f"расшареного файла нет (HTTP {e.code})"
            if e.code in (401, 403):
                return None, f"просят авторизацию (HTTP {e.code})"
            if e.code in (429, 503):
                wait = int(e.headers.get("Retry-After") or 0) or int(delay)
                log(f"  яндекс тормозит ({e.code}), жду {wait} c")
                time.sleep(min(wait, 180))
                delay = min(delay * 2, 180)
            else:
                body = e.read()[:200].decode("utf-8", "replace").strip()
                return None, f"HTTP {e.code}: {body[:120]}"
        except Exception as e:  # noqa: BLE001 — таймауты и обрывы тут обычное дело
            log(f"  сеть: {e!r}, повтор через {delay:.0f} c")
            time.sleep(delay)
            delay = min(delay * 2, 60)
    return None, "яндекс не отвечает"

def resources(link, path=None, offset=0):
    params = {"public_key": link, "limit": PAGE, "offset": offset}
    if path:
        params["path"] = path
    return request(API, params)


def download_link(link, path=None):
    params = {"public_key": link}
    if path:
        params["path"] = path
    return request(API + "/download", params)


def walk(link, path=None):
    """Расшаренная папка -> список файлов внутри, рекурсивно и постранично."""
    out, offset = [], 0
    while True:
        folder, err = resources(link, path, offset)
        if folder is None:
            log(f"  папку {path or 'cor'} разобрать не вышло: {err}")
            return out
        items = folder.get("_embedded", {}).get("items") or []
        for entry in items:
            if entry.get("type") == "dir":
                out += walk(link, entry["path"])
            else:
                out.append(entry)
        if len(items) < PAGE:
            return out
        offset += len(items)
        time.sleep(args_pause)


args_pause = 1.0        # подменяется из main(), чтобы walk умел притормаживать


# ---------------------------------------------------------------- состояние


def load_state():
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save_state():
    """Перечитывает файл и обновляет только свои ключи: если параллельно работает ещё
    один режим, его записи не потеряются (иначе файл пришлось бы качать заново)."""
    fresh = load_state()
    fresh.update(state)
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(fresh, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(STATE)


def rel(path):
    return path.as_posix()


def safe(name):
    """Имя с диска -> имя на диске local: без слэшей и запрещённых символов."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name[:120] or "file"


def entry_key(link, in_path):
    return link + (in_path or "")


# ---------------------------------------------------------------- что отдаёт ссылка


def files_of(item):
    """Файлы за ссылкой (ссылка = файл или папка). Метаданные кэшируются в состоянии."""
    link = item["url"]
    cur = state.setdefault(link, {"page": item["page"], "label": item["name"]})
    if cur.get("status") == "gone":
        return []
    if cur.get("files") is None:
        meta, err = resources(link)
        if meta is None:
            cur["status"] = "gone" if "нет" in err else "error"
            cur["error"] = err
            save_state()
            return []
        if meta.get("type") == "dir":
            cur["files"] = [{"in_path": f["path"], "name": f["name"], "size": f.get("size") or 0,
                             "md5": f.get("md5")} for f in walk(link)]
        else:
            cur["files"] = [{"in_path": None, "name": meta["name"], "size": meta.get("size") or 0,
                             "md5": meta.get("md5")}]
        cur["status"] = "ok"
        save_state()
    return [{**item, "in_path": f["in_path"], "meta": f} for f in cur["files"]]


# ---------------------------------------------------------------- скачивание


class Throttle:
    """Ограничение скорости: не быстрее args.bwlimit байт/с."""

    def __init__(self):
        self.until = time.time()

    def wait(self, nbytes, bps):
        if not bps:
            return
        now = time.time()
        self.until = max(self.until, now) + nbytes / bps
        sleep = self.until - now
        if sleep > 0:
            time.sleep(sleep)


BRAKE = Throttle()


def md5sum(path):
    h = hashlib.md5()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fetch(entry, args):
    """Один файл: доканчивает .part, проверяет размер и md5. Возвращает статус."""
    link, meta = entry["url"], entry["meta"]
    key = entry_key(link, entry["in_path"])
    size, want_md5 = meta["size"], meta.get("md5")
    folder = ROOT / entry["page"]
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / safe(meta["name"])
    state[key] = {**state.get(key, {}), "page": entry["page"], "url": link,
                  "in_path": entry.get("in_path"), "file": rel(final),
                  "size": size, "md5": want_md5}

    if final.exists() and final.stat().st_size == size:
        state[key]["status"] = "done"
        return "skip"

    where, err = download_link(link, entry["in_path"])
    if where is None:
        state[key]["status"] = "gone" if "нет" in err else "error"
        state[key]["error"] = err
        log(f"  ! {rel(final)}: {err}")
        return state[key]["status"]

    url = where["href"]
    params = where.get("params") or {}
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)

    part = final.with_name(final.name + ".part")
    got = part.stat().st_size if part.exists() else 0
    if got > size:                     # недокачанный .part от другой ревизии файла
        part.unlink(missing_ok=True)
        got = 0
    if got == size:
        part.replace(final)

    while got < size:
        if over_budget(args):
            break
        headers = {"User-Agent": UA}
        if got:
            headers["Range"] = f"bytes={got}-"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                        timeout=120) as r:
                if got and r.status != 206:      # Range не приняли — качаем заново
                    got = 0
                with part.open("ab" if got else "wb") as out:
                    while True:
                        block = r.read(CHUNK)
                        if not block:
                            break
                        out.write(block)
                        got += len(block)
                        BRAKE.wait(len(block), args.bwlimit)
                        if over_budget(args):
                            break
        except Exception as e:  # noqa: BLE001 — обрыв посреди файла это штатная ситуация
            log(f"  обрыв {final.name} на {got / 1024 / 1024:.1f} МБ: {e!r}, продолжим")
            time.sleep(3)
            break

    state[key]["got"] = got
    if got < size:
        state[key]["status"] = "partial"
        log(f"  ~ {rel(final)}: пока {got / 1024 / 1024:.1f} из {size / 1024 / 1024:.1f} МБ")
        return "partial"

    part.replace(final)
    if want_md5 and not args.fast:
        if md5sum(final).lower() != want_md5.lower():
            final.unlink(missing_ok=True)
            state[key]["status"] = "error"
            state[key]["error"] = "md5 не совпал, файл удалён"
            log(f"  ! {rel(final)}: md5 не совпал")
            return "error"
    state[key]["status"] = "done"
    log(f"  + {rel(final)} ({size / 1024 / 1024:.1f} МБ)")
    return "done"


# ---------------------------------------------------------------- режимы


def each_file(args):
    """Качает по списку раундами.

    Раунды нужны потому, что список растёт: страницы вебархива докачиваются параллельно,
    collect_downloads докладывает в downloads.json новые ссылки, а перечитать файл без
    перезапуска процесса иначе невозможно. Скачанное пропускается, так что повтор бесплатный.
    """
    for rnd in range(1, max(1, args.rounds) + 1):
        data = json.loads(LIST.read_text(encoding="utf-8"))
        items = data["items"]
        if args.only:
            items = [i for i in items if args.only in i["url"] or args.only in i["page"]]
        log(f"раунд {rnd}/{max(1, args.rounds)}: ссылок в списке {len(items)}")
        for n, item in enumerate(items, 1):
            if over_budget(args):
                log("бюджет запуска кончился — запускай снова, продолжится с этого места")
                return
            files = files_of(item)
            if not files:
                log(f"[{n}/{len(items)}] {item['url']}: {state.get(item['url'], {}).get('error', 'пусто')}")
                continue
            for entry in files:
                if over_budget(args):
                    break
                if state.get(entry_key(entry["url"], entry["in_path"]), {}).get("status") == "done":
                    continue
                log(f"[{n}/{len(items)}] {item['url']} {entry['in_path'] or ''}")
                fetch(entry, args)
                save_state()
            time.sleep(args.pause)
        if rnd < args.rounds:
            time.sleep(args.round_pause)


def cmd_meta(args):
    """Только метаданные: чтобы знать объём до начала скачивания."""
    data = json.loads(LIST.read_text(encoding="utf-8"))
    items = data["items"]
    if args.only:
        items = [i for i in items if args.only in i["url"] or args.only in i["page"]]
    total = known = dirs = 0
    for n, item in enumerate(items, 1):
        if over_budget(args):
            break
        files = files_of(item)
        size = sum(f["meta"]["size"] for f in files)
        total += size
        known += len(files)
        dirs += 1 if len(files) > 1 else 0
        log(f"[{n}/{len(items)}] {len(files)} файл(ов), {size / 1024 / 1024:.1f} МБ  {item['url']}")
        time.sleep(args.pause)
    save_state()
    log(f"известно файлов: {known} (папок: {dirs}), объём: {total / 1024 / 1024 / 1024:.2f} ГБ")


def cmd_check(args):
    bad = 0
    for entry in state.values():
        if entry.get("status") != "done":
            continue
        path = Path(entry["file"])
        if not path.exists():
            log(f"  пропал файл: {entry['file']}")
        elif entry.get("size") and path.stat().st_size != entry["size"]:
            log(f"  размер не тот: {entry['file']}")
        else:
            continue
        entry["status"] = "partial"
        bad += 1
    save_state()
    log(f"требуют докачки: {bad}")


def cmd_report(args):
    def how(status):
        return [v for v in state.values() if v.get("status") == status]

    done, partial = how("done"), how("partial")
    gone, error = how("gone"), how("error")
    gb = sum(v.get("size", 0) for v in done)
    log(f"готово: {len(done)} файлов на {gb / 1024 / 1024 / 1024:.2f} ГБ")
    log(f"не докачано: {len(partial)}, недоступно: {len(gone)}, ошибок: {len(error)}")
    for v in error[:10]:
        log(f"  ! {v.get('page')} ({v.get('file')}): {v.get('error')}")


def cmd_links(args):
    """Пишет data/sounds.yml: какие архивы уже лежат в sounds/, чтобы шаблон вёл
    ссылку на локальную копию, а ссылку яндекса оставлял запасной.
    Режим можно запускать хоть каждый час — он читает только состояние, качать не будет."""
    rows = {}
    for entry in state.values():
        if entry.get("status") != "done" or not entry.get("url"):
            continue
        rows.setdefault(entry["url"], []).append({
            "path": "/" + entry["file"],
            "name": Path(entry["file"]).name,
            "size": entry.get("size") or 0,
        })
    for files in rows.values():
        files.sort(key=lambda f: f["name"])

    DATA.parent.mkdir(exist_ok=True)
    lines = ["# Локальные копии архивов со звуками: ссылка страницы -> файлы в sounds/.",
             "# Сгенерировано python scripts/fetch_sounds.py links по _original/sounds-state.json.",
             "# Пока ссылки нет в этом списке, страница отдаёт ссылку на Яндекс.Диск.", ""]
    for url in sorted(rows):
        lines.append(f"{json.dumps(url, ensure_ascii=False)}:")
        for f in rows[url]:
            lines.append(f"  - path: {json.dumps(f['path'], ensure_ascii=False)}")
            lines.append(f"    name: {json.dumps(f['name'], ensure_ascii=False)}")
            lines.append(f"    size: {f['size']}")
    DATA.write_text("\n".join(lines) + "\n", encoding="utf-8")
    total = sum(f["size"] for files in rows.values() for f in files)
    log(f"data/sounds.yml: {len(rows)} ссылок имеют локальную копию, "
        f"{total / 1024 / 1024 / 1024:.2f} ГБ")
    if rows:
        log("   чтобы локальные ссылки открывались, sounds/ должен отдаваться по /sounds/:")
        log("   nginx: location /sounds/ { alias .../rakovanie/sounds/; }   (в public архивы не копируются)")
        log("   локально: mklink /J public\\sounds sounds — hugo --gc через ссылку не удаляет;")
        log("   в static/ ссылку не ставь: сборка спотыкается «Incorrect function»")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", nargs="?", default="get",
                    choices=("meta", "get", "check", "report", "links"))
    ap.add_argument("--budget", type=int, default=0, help="секунд на запуск, 0 — без лимита")
    ap.add_argument("--bwlimit", type=int, default=0, help="байт/с, 0 — не ограничивать")
    ap.add_argument("--pause", type=float, default=1.0, help="пауза между ссылками")
    ap.add_argument("--rounds", type=int, default=1,
                    help="сколько раз перечитать список и доскачать новое (список растёт "
                         "вместе с вебархивом)")
    ap.add_argument("--round-pause", type=int, default=180, dest="round_pause",
                    help="секунд между раундами")
    ap.add_argument("--only", default="", help="только ссылки, где в url или адресе страницы есть это")
    ap.add_argument("--fast", action="store_true", help="не сверять md5")
    args = ap.parse_args()

    if not LIST.exists():
        sys.exit("сначала python scripts/collect_downloads.py")
    global state, args_pause
    state, args_pause = load_state(), args.pause
    ROOT.mkdir(exist_ok=True)

    (cmd_meta if args.mode == "meta" else cmd_check if args.mode == "check"
     else cmd_report if args.mode == "report" else cmd_links if args.mode == "links"
     else each_file)(args)
    # links только читает состояние и пишет data/sounds.yml — сохранение состояния
    # перетёрло бы прогресс параллельно работающей закачки.
    if args.mode != "links":
        save_state()


if __name__ == "__main__":
    main()
