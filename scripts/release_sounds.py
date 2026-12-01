#!/usr/bin/env python3
"""Заливает скачанные архивы звуков в GitHub Releases и пишет data/soundsgh.json.

    python scripts/release_sounds.py --dry-run          # показать, что бы залил (без сети)
    python scripts/release_sounds.py --limit 100        # порция за запуск
    GITHUB_TOKEN=... python scripts/release_sounds.py   # сам заливающий запуск

Зачем это нужно: в git архивы не кладём (гигабайты), а на GitHub Pages кнопок «скачать
из /sounds/» не за чем — там звуков нет. Поэтому копии уезжают в один релиз (`sounds`),
а сборка Pages ведёт кнопки на него. Локальная копия в sounds/ остаётся как была.

Откуда берёт список: _original/sounds-state.json (то, что реально скачано и проверено по
размеру и md5). Файлы берутся из sounds/ по тем же путям.

Имена ассетов. В релизе нет каталогов, поэтому путь сворачивается в имя:
`sounds/main/groot/звуки.rar` -> `main--groot--zvuki.rar`. Разделитель — двойной дефис:
одинарный есть в самих слагах, и `main--a--b-c.rar` нельзя спутать с `main--a-b--c.rar`.
Кириллица в именах транслитерируется (адрес загрузки кодируется и так, но ASCII надёжнее),
пробелы становятся подчёркиванием.

data/soundsgh.json — та же структура, что у data/sounds.yml, только path ведёт на релиз.
Ссылка попадает туда только если ассет на релизе есть: битых кнопок не будет, а не залитое
страница по-прежнему отдаёт как ссылку на Яндекс.Диск. Прошлые строки сохраняются: прогон
на свежем машинном раннере видит только свои файлы, а релиз — все.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath

STATE = Path("_original/sounds-state.json")
DATA = Path("data/soundsgh.json")
TAG = "sounds"
API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
UA = "rakovanie-release/1.0"

# транслитерация та же, что в слагах страниц (davydov, zhirinovskij, khulegan)
TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh",
    "з": "z", "и": "i", "й": "ij", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu",
    "я": "ya",
}


def log(msg):
    print(msg, flush=True)


def translit(text):
    out = []
    for ch in text:
        low = ch.lower()
        if low in TRANSLIT:
            t = TRANSLIT[low]
            out.append(t[:1].upper() + t[1:] if ch != low and t else t)
        else:
            out.append(ch)
    return "".join(out)


def repo_download(repo):
    """Базовый адрес загрузок релиза."""
    return f"https://github.com/{repo}/releases/download/{TAG}"


def asset_name(relpath):
    """sounds/main/groot/звук 1.rar -> main--groot--zvuk_1.rar"""
    parts = PurePosixPath(relpath.replace("\\", "/")).parts
    if parts and parts[0] == "sounds":
        parts = parts[1:]
    name = "--".join(translit(p) for p in parts)
    name = re.sub(r"\s+", "_", name)
    name = re.sub(r"[^A-Za-z0-9._()\-]", "_", name)
    return name or "sound"


def dedupe(names):
    """Гарантирует уникальность имён ассетов: два разных файла не должны спорить за имя.

    Вход — отсортированный список путей, выход — путь -> имя ассета.
    """
    used, out = set(), {}
    for path in names:
        base = asset_name(path)
        name, n = base, 2
        while name in used:
            stem, dot, ext = base.rpartition(".")
            name = f"{stem}-{n}{dot}{ext}" if dot else f"{base}-{n}"
            n += 1
        used.add(name)
        out[path] = name
    return out


def local_files():
    """Путь -> {url, size} по состоянию закачки: берём только полностью скачанные."""
    if not STATE.exists():
        log(f"нет {STATE}: сначала python scripts/fetch_sounds.py get")
        return {}
    state = json.loads(STATE.read_text(encoding="utf-8"))
    out = {}
    for entry in state.values():
        if entry.get("status") != "done" or not entry.get("file") or not entry.get("url"):
            continue
        path = entry["file"].replace("\\", "/").lstrip("/")
        if not Path(path).exists():
            continue
        out[path] = {"url": entry["url"], "size": entry.get("size") or Path(path).stat().st_size}
    return out


# ---------------------------------------------------------------- api github


class Github:
    def __init__(self, repo, token):
        self.repo = repo
        self.token = token

    def call(self, method, url, body=None, raw=None, size=0, timeout=120):
        """Один запрос к api. body — dict (json), raw — открываемый файл (загрузка)."""
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = {"User-Agent": UA, "Authorization": f"Bearer {self.token}",
                   "Accept": "application/vnd.github+json",
                   "X-GitHub-Api-Version": "2022-11-28"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        if raw is not None:
            headers["Content-Type"] = "application/octet-stream"
            headers["Content-Length"] = str(size)
        delay = 5.0
        for attempt in range(5):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    text = r.read().decode("utf-8", "replace")
                    return (json.loads(text) if text.strip() else {}), None
            except urllib.error.HTTPError as e:
                text = e.read().decode("utf-8", "replace")[:200]
                if e.code == 404:
                    return None, "404"
                if e.code in (401, 403) and "rate limit" not in text.lower():
                    return None, f"HTTP {e.code}: {text}"      # нет прав — повторять бессмысленно
                if attempt == 4:
                    return None, f"HTTP {e.code}: {text}"
                time.sleep(delay)                              # 429/5xx: лимиты и проседания
                delay = min(delay * 2, 60)
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt == 4:
                    return None, f"обрыв: {exc}"
                time.sleep(delay)
                delay = min(delay * 2, 60)
        return None, "не получилось"

    def release(self, create_notes):
        """Релиз по тегу TAG; создаёт, если его ещё нет."""
        found, _ = self.call("GET", f"{API}/repos/{self.repo}/releases/tags/{TAG}")
        if found:
            return found, None
        created, err = self.call("POST", f"{API}/repos/{self.repo}/releases", {
            "tag_name": TAG, "name": "Архивы звуков",
            "draft": False, "prerelease": False, "body": create_notes})
        return created, err

    def assets(self, release_id):
        """Уже залитые имена (страницами)."""
        names, page = set(), 1
        while True:
            batch, err = self.call("GET", f"{API}/repos/{self.repo}/releases/{release_id}/assets"
                                        f"?per_page=100&page={page}")
            if not batch:
                return names
            names |= {a["name"] for a in batch}
            if len(batch) < 100:
                return names
            page += 1

    def upload(self, release_id, name, path, size):
        url = (f"{UPLOADS}/repos/{self.repo}/releases/{release_id}/assets"
               f"?name={urllib.parse.quote(name)}")
        with open(path, "rb") as fh:
            return self.call("POST", url, raw=fh, size=size, timeout=900)


def write_mapping(rows, repo):
    """data/soundsgh.json: ссылка страницы -> файлы на релизе (та же форма, что sounds.yml).

    Файл читается и Hugo (data/*.json), и этим скриптом, поэтому он json, а не yaml:
    следующий прогон на свежем раннере не знает про файлы прошлых прогонов и обязан
    сохранить то, что уже уехало в релиз раньше.
    """
    DATA.parent.mkdir(exist_ok=True)
    out = {"_about": f"копии архивов в релизе {repo}/{TAG}; сгенерировано scripts/release_sounds.py"}
    out.update(rows)
    tmp = DATA.with_suffix(".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                   encoding="utf-8")
    tmp.replace(DATA)


def read_mapping():
    """То, что уже опубликовано раньше (иначе новый прогон на чистом раннере это бы стёр)."""
    if not DATA.exists():
        return {}
    try:
        rows = json.loads(DATA.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        log(f"{DATA} не читается — перезапишем с нуля")
        return {}
    rows.pop("_about", None)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY") or "systemdfan/rakovanie.ru")
    ap.add_argument("--token", default=os.environ.get("GITHUB_TOKEN") or "")
    ap.add_argument("--limit", type=int, default=0, help="сколько ассетов залить за запуск")
    ap.add_argument("--pause", type=int, default=1, help="секунд между загрузками")
    ap.add_argument("--dry-run", action="store_true", help="не трогать github, только показать план")
    args = ap.parse_args()

    files = local_files()
    if not files:
        return 1
    names = dedupe(sorted(files))
    total = sum(v["size"] for v in files.values())
    log(f"готово к заливке: {len(files)} файлов, {total / 1024 / 1024 / 1024:.2f} ГБ")

    if args.dry_run:
        for path in sorted(files)[:15]:
            log(f"  {names[path]:<48} <- {path}")
        log(f"  ... всего {len(files)}. пример ссылки:")
        log(f"  {repo_download(args.repo)}/{sorted(names.values())[0]}")
        return 0

    if not args.token:
        log("нет токена: GITHUB_TOKEN=... (в workflow он есть)")
        return 2

    gh = Github(args.repo, args.token)
    release, err = gh.release("Архивы звуков rakovanie.ru — копия ссылок с яндекс.диска, "
                              "залита scripts/release_sounds.py.")
    if not release:
        log(f"релиз недоступен: {err}")
        return 2
    have = gh.assets(release["id"])
    todo = [p for p in sorted(files) if names[p] not in have]
    log(f"релиз {release['html_url']}: ассетов {len(have)}, доливаем {len(todo)}")

    if args.limit:
        todo = todo[:args.limit]
        log(f"за этот запуск не больше {args.limit}")

    uploaded, failed = [], []
    for i, path in enumerate(todo, 1):
        name, size = names[path], files[path]["size"]
        _, err = gh.upload(release["id"], name, path, size)
        if err:
            failed.append((name, err))
            log(f"  ! [{i}/{len(todo)}] {name}: {err}")
        else:
            uploaded.append(name)
            log(f"  + [{i}/{len(todo)}] {name} ({size / 1024 / 1024:.1f} МБ)")
        time.sleep(args.pause)

    # в список попадают те, что точно лежат на релизе: и из этого запуска, и из прошлых
    present = set(uploaded) | have
    rows = read_mapping()
    fresh = 0
    for path, info in files.items():
        if names[path] not in present:
            continue
        link = (f"https://github.com/{repo_download(args.repo)}/{TAG}/"
                f"{urllib.parse.quote(names[path])}")
        known = {f["path"] for f in rows.get(info["url"], [])}
        if link in known:
            continue
        fresh += 1
        rows.setdefault(info["url"], []).append({
            "path": link, "name": Path(path).name, "size": info["size"]})
    write_mapping(rows, args.repo)
    size = sum(f["size"] for v in rows.values() for f in v)
    log(f"залито {len(uploaded)}, ошибок {len(failed)}; {DATA}: {len(rows)} ссылок "
        f"(новых {fresh}), {size / 1024 / 1024 / 1024:.2f} ГБ")
    for name, err in failed[:5]:
        log(f"  ! {name}: {err}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
