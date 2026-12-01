#!/usr/bin/env python3
"""Качает страницы и картинки rakovanie.ru из Wayback Machine.

    python scripts/fetch_site.py pages     # html всех страниц из docs.json
    python scripts/fetch_site.py assets    # картинки, на которые ссылается скачанный html

Файлы складываются в _original/site/ один в один по путям исходного сайта:
    _original/site/main/groot.html          страница
    _original/site/main/groot/photo.jpg     картинки этой страницы
Повторный запуск пропускает то, что уже скачано и похоже на страницу.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

TS = "20210128062924"          # снимок, с которого всё разбираем
SITE = Path("_original/site")
DOCS = Path("_original/docs.json")
# CDX — индекс архива: по нему видно, какой именно снимок каждого файла лежит и по какому
# адресу он отдаётся. Без него приходится гадать между id_/im_/годом и ловить 404.
CDX = "http://web.archive.org/cdx/search/cdx"
CDX_CACHE = Path("_original/cdx-imgs.json")
# Картинки, которых в архиве нет (проверены по CDX и отвечают 404 всегда). Без этого списка
# каждый раунд заново долбил бы ~130 скриншотов инструкций, которых не сохраняли.
MISSING = Path("_original/fetch-missing.json")
CDX_SECTIONS = ("main", "help", "poleznoe", "drugie-proekty")
CDX_MIMES = ("image/jpeg", "image/png", "image/gif")
CDX_TIMEOUT = 120        # CDX считает ответ, а не «медленный»: обычные лимиты его рвут
CDX_RETRIES = 5
CDX_PAUSE = 20           # секунд между запросами: 503 от CDX — это про частоту
# Тяжёлые запросы (весь домен) архив закрывает своей страницей «Temporarily Offline»,
# поэтому спрашиваем по одному разделу.
CONCURRENCY = 1
IMG_SUFFIXES = (".jpg", ".jpeg", ".png", ".gif", ".webp")
TIMEOUT = 25              # секунд на одну попытку: страницы ~7 КБ, картинки ~30 КБ
RETRIES = 3               # повторов на адрес (curl --retry), с задержкой 2 с
STALL_LIMIT = 5120        # байт/с
STALL_TIME = 15           # если медленнее STALL_LIMIT столько секунд — разорвать:
                          # зависшее соединение иначе висит до --max-time
PAUSE = 0.5               # пауза между файлами: archive.org режет частые обращения
UA = "Mozilla/5.0 (compatible; rakovanie-import/1.0)"
CURL = "curl.exe"         # транспорт: urllib сдаётся при обрывах соединения сильнее

_print = threading.Lock()
# Каталог для тела ответов: свой на процесс, чтобы параллельные закачки не дрались за файл.
_TMP = Path(tempfile.mkdtemp(prefix="rakovanie-"))


def _drop(path):
    """Удаляет файл, не падая: на Windows его может держать антивирус."""
    try:
        path.unlink()
    except OSError:
        pass

MARKERS = ('class="content"', 'class="choose"', '<div class="header-wrap"')
# Архив охотно отдаёт свои служебные страницы вместо ответа сайта; их надо качать заново.
ARCHIVE_NOTES = ("Internet Archive: Temporarily Offline",
                 "Got an HTTP 302 response at crawl time",
                 "This URL is excluded from the Wayback Machine",
                 "Wayback Machine has not archived that URL")


def log(msg):
    with _print:
        print(msg, flush=True)


def get(url, leisurely=False):
    """Качает url через curl. Возвращает (bytes, None) либо (None, причина).

    До archive.org сейчас доходит меньше половины соединений (curl: (7), у urllib это
    10061/10054), поэтому качаем упорно: curl повторяет и после отказа в соединении, и
    после 404 (--retry-all-errors). Проверено на картинках, которые отвечали 404: на
    третьей-четвёртой попытке они отдаются целиком.

    leisurely=True — для запросов к CDX-индексу: сервер сам считает ответ, поэтому
    первые байты могут не идти минуту. Обрывать их по скорости нельзя, иначе индекс
    собирается ровно на один раздел.
    """
    # файл должен быть уникален: страницы и картинки качаются двумя процессами, и на
    # общем имени они дрались бы (PermissionError WinError 32 на unlink).
    body = _TMP / f"body-{os.getpid()}-{threading.get_ident()}.tmp"
    _drop(body)
    limit, retries, delay = (CDX_TIMEOUT, CDX_RETRIES, 10) if leisurely else (TIMEOUT, RETRIES, 2)
    cmd = [CURL, "-sS", "-L", "--max-time", str(limit), "--retry", str(retries),
           "--retry-all-errors", "--retry-connrefused", "--retry-delay", str(delay)]
    if not leisurely:     # картинки — по 30 КБ: висеть на медленном соединении незачем
        cmd += ["--speed-limit", str(STALL_LIMIT), "--speed-time", str(STALL_TIME)]
    cmd += ["-A", UA, "-H", "Accept: */*", "-w", "%{http_code} %{url_effective}",
            "-o", str(body), url]
    try:
        run = subprocess.run(cmd, capture_output=True, text=True,
                             timeout=limit * (retries + 2))
    except subprocess.TimeoutExpired:
        _drop(body)
        return None, "curl не завершился"
    code, _, final = (run.stdout or "").strip().partition(" ")
    if not body.exists():
        return None, f"не скачалось, код {code or '?'}: {(run.stderr or '').strip()[:120]}"
    data = body.read_bytes()
    _drop(body)
    if code == "000" or code[:1] in ("4", "5"):
        return None, f"HTTP {code}"
    if "web.archive.org" not in final:
        return None, f"ушло с archive.org на {final}"
    if not data:
        return None, f"пустой ответ, код {code}"
    if any(n in data[:4096].decode("utf-8", "replace") for n in ARCHIVE_NOTES):
        return None, "ответ архива, не страницы сайта"
    return data, None


def looks_like_site(body):
    txt = body.decode("utf-8", "replace")
    return any(m in txt for m in MARKERS)


def site_path(original):
    """https?://rakovanie.ru/<path> -> <path>: то, куда файл ляжет в _original/site."""
    m = re.match(r"https?://[^/]+(/.*)$", original)
    if not m:
        return None
    return m.group(1).split("?")[0].lstrip("/") or None


_CDX = None


def cdx_index():
    """Запомненный индекс: путь картинки -> точный снимок. Пустой, если ещё не просили."""
    global _CDX
    if _CDX is None:
        _CDX = json.loads(CDX_CACHE.read_text(encoding="utf-8")) if CDX_CACHE.exists() else {}
    return _CDX


def load_missing():
    """Пути картинок, которых в архиве нет. Перечитывается каждый раз: список растёт
    в процессе, а раунды пересобирают задание заново."""
    return set(json.loads(MISSING.read_text(encoding="utf-8"))) if MISSING.exists() else set()


def save_missing(paths):
    MISSING.parent.mkdir(parents=True, exist_ok=True)
    tmp = MISSING.with_suffix(".tmp")
    tmp.write_text(json.dumps(sorted(paths), ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(MISSING)


def cmd_cdx(args):
    """Спрашивает индекс архива (CDX), какие снимки картинок в нём лежат.
    Список `<img>` из скачанного html находит меньше: скриншоты инструкций и фото паков,
    чью страницу ещё не скачали, в нём не появляются. Индекс отвечает на оба вопроса сразу:
    что вообще сохранилось и по какому timestamp это отдаётся без 404.
    """
    index = dict(cdx_index())
    for section in CDX_SECTIONS:
        for mime in CDX_MIMES:
            url = (f"{CDX}?url=rakovanie.ru/{section}/*&output=text&fl=timestamp,original"
                   f"&filter=statuscode:200&filter=mimetype:{mime}")
            body, err = get(url, leisurely=True)
            time.sleep(CDX_PAUSE)
            if body is None:
                log(f"  {section:15} {mime:12} {err}")
                continue
            shots = {}
            for line in body.decode("utf-8", "replace").splitlines():
                ts, _, original = line.strip().partition(" ")
                if not len(ts) == 14 or not ts.isdigit():
                    continue
                path = site_path(original)
                if path:
                    shots.setdefault(path, []).append((ts, original))
            for path, cands in shots.items():
                # ближе всего снимок не позже нужной даты, а если его нет — самый ранний
                older = sorted(t for t in cands if t[0] <= TS)
                index[path] = {"ts": (older or sorted(cands))[-1][0],
                               "original": (older or sorted(cands))[-1][1]}
            log(f"  {section:15} {mime:12} адресов {len(shots)}, всего в индексе {len(index)}")
    CDX_CACHE.parent.mkdir(parents=True, exist_ok=True)
    CDX_CACHE.write_text(json.dumps(index, ensure_ascii=False, indent=1, sort_keys=True),
                         encoding="utf-8")
    have = sum(1 for p in index if (SITE / p).exists())
    log(f"индекс: {len(index)} картинок, из них скачано {have}, не хватает {len(index) - have}")


def variants(path, kind="page"):
    """Формы адреса одного файла в архиве.

    У архива один и тот же файл может быть сохранён только под одним из вариантов:
    точный снимок id_, картинка im_, «ближайший снимок года». Пробуем по очереди,
    иначе половина картинок теряется с HTTP 404 там, где файл на самом деле есть.

    Если индекс (cmd_cdx) знает точный снимок файла, он идёт первым: по нему файл
    отдаётся всегда, угадывать не надо.
    """
    orig = f"https://rakovanie.ru/{path.lstrip('/')}"
    base = "https://web.archive.org/web/"
    urls = []
    hit = cdx_index().get(path)
    if hit:
        urls.append(f"{base}{hit['ts']}id_/{hit['original']}")
    if kind == "asset":
        return urls + [f"{base}{TS}id_/{orig}", f"{base}{TS}im_/{orig}", f"{base}{TS[:4]}id_/{orig}"]
    return urls + [f"{base}{TS}id_/{orig}", f"{base}{TS[:4]}id_/{orig}"]


def save(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(body)
    tmp.replace(path)


def want_pages():
    docs = json.loads(DOCS.read_text(encoding="utf-8"))
    items = docs["packs"] + docs["pages"]
    jobs = []
    for it in items:
        jobs.append((variants(it["path"], "page"), Path(SITE) / (it["path"] + ".html")))
    return jobs


def want_assets():
    """Картинки, на которые ссылается скачанный html (photo.jpg, photo2.png, ...)."""
    jobs, seen = [], set()
    for html in sorted(SITE.rglob("*.html")):
        base = html.relative_to(SITE).with_suffix("").as_posix()  # main/groot, всегда через /
        body = html.read_text(encoding="utf-8", errors="replace")
        for src in re.findall(r"""<img[^>]+src=["']([^"']+)["']""", body):
            if src.startswith(("http", "//", "data:")) or "/_static/" in src:
                continue
            # в исходном сайте картинки лежали рядом со страницей
            target = Path(SITE) / base / Path(src).name
            key = (str(target), src)
            if key in seen:
                continue
            seen.add(key)
            jobs.append((variants(f"{base}/{src.lstrip('/')}", "asset"), target))
        for src in re.findall(r"""href=["']([^"']+\.(?:zip|rar|7z|mp3))["']""", body, re.I):
            log(f"пропущен архив: {html.name} -> {src}")

    # и то, что знает индекс архива, но чего в скачанном html нет: скриншоты инструкций,
    # фото паков, чьи страницы ещё не докачаны
    targets = {str(t) for _, t in jobs}
    for path in sorted(cdx_index()):
        target = Path(SITE) / Path(path)
        if str(target) in targets or target.suffix.lower() not in IMG_SUFFIXES:
            continue
        jobs.append((variants(path, "asset"), target))

    # порядок важен: то, про что индекс знает наверняка, и паки — первыми. Иначе очередь
    # из rglob по алфавиту начинается с drugie-proekty/*, которых в архиве нет, и до
    # настоящих фото дело доходит в самом конце.
    # Картинки, которых в архиве не было никогда, долбить каждый раунд бессмысленно:
    # их сюда добавил fetch_site.py cdx, и он же молчит про те, что не сохранялись.
    lost = load_missing()
    if lost:
        before = len(jobs)
        jobs = [j for j in jobs if j[1].relative_to(SITE).as_posix() not in lost]
        if before != len(jobs):
            log(f"не долбит отсутствующее: {before - len(jobs)} адресов (список {MISSING})")
    index = cdx_index()

    def priority(job):
        path = job[1].relative_to(SITE).as_posix()
        return (0 if path in index else 1, 0 if path.startswith("main/") else 1, path)

    jobs.sort(key=priority)
    return jobs


def run(jobs, what):
    done = errors = skipped = 0
    todo = []
    for urls, path in jobs:
        if path.exists() and path.stat().st_size > 0:
            skipped += 1
            continue
        todo.append((urls, path))
    log(f"{what:6}: нужно {len(jobs)}, уже есть {skipped}, качаем {len(todo)}")

    results = Queue()
    gone, gone_lock = set(), threading.Lock()

    def work(job):
        nonlocal done, errors
        urls, path = job
        if path.exists():
            return
        rel = path.relative_to(SITE).as_posix()
        body, errs = None, []
        for url in urls:
            body, err = get(url)
            time.sleep(PAUSE)
            errs.append(str(err))
            if body is not None:
                break
        if body is None:
            # 404 по всем формам адреса у файла, про которого CDX-индекс молчит, — это
            # «в архиве не сохранялось». Записываем в _original/fetch-missing.json и
            # больше не пробуем: иначе ~130 скриншотов гоняются каждый раунд вхолостую.
            errors += 1
            if rel not in cdx_index() and errs and all(e.startswith("HTTP 404") for e in errs):
                with gone_lock:
                    gone.add(rel)
                results.put((rel, "нет в архиве"))
                log(f"  - {rel}: нет в архиве")
                return
            results.put((rel, errs[-1]))
            log(f"  ! {rel}: {errs[-1]}")
            return
        if path.suffix == ".html" and not looks_like_site(body):
            errors += 1
            results.put((str(path.relative_to(SITE)), "не похоже на страницу сайта"))
            log(f"  ! {path.relative_to(SITE)}: не похоже на страницу сайта")
            return
        save(path, body)
        done += 1
        if done % 25 == 0:
            log(f"  … {done}")

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        list(pool.map(work, todo))

    if gone:
        save_missing(load_missing() | gone)
        log(f"добавлено в «нет в архиве»: {len(gone)} (файл {MISSING}, удали его, чтобы попробовать снова)")

    report = Path(f"_original/fetch-{what}.log.json")
    report.write_text(json.dumps(sorted(results.queue), ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"{what}: скачано {done}, ошибок {errors}, отчёт {report}")
    return len(todo) - done


def opt(name, default):
    """--rounds 8 -> 8"""
    return int(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "pages"
    if phase == "cdx":
        cmd_cdx(None)
        return
    if not DOCS.exists():
        sys.exit("сначала python scripts/collect_list.py")
    maker = want_pages if phase == "pages" else want_assets
    # Архив то отваливается, то режет запросы, поэтому несколько раундов с паузами:
    # скачанное пропускается, недостающее пробуется заново.
    rounds, pause = opt("--rounds", 1), opt("--pause", 90)
    for number in range(1, rounds + 1):
        left = run(maker(), phase)
        if left == 0:
            log("всё на месте")
            break
        if number < rounds:
            log(f"раунд {number}: не хватает {left}, через {pause} с повторяем")
            time.sleep(pause)


if __name__ == "__main__":
    main()
