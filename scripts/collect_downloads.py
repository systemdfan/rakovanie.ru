#!/usr/bin/env python3
"""Собирает ссылки на архивы звуков и пишет _original/downloads.json.

    python scripts/collect_downloads.py             # по скачанному html (_original/site)
    python scripts/collect_downloads.py --content   # по front-matter страниц content/

Первый режим — основной при переносе: смотрит исходный html, берёт ссылки из блока `.sound`
(там лежат все «Скачать для …») и печатает сводку по хостам — по ней видно, что качается
напрямую, а что через api яндекс.диска.

Второй нужен там, где `_original/` нет: в GitHub Actions, откуда архивы звуков уезжают в
Releases. Ссылки уже перенесены в front-matter страниц (`[[params.downloads]]`), их и читаем.

Формат выхода:

    {"items": [{"page": "main/groot", "name": "Скачать для CS: Source",
                "kind": "css", "url": "https://yadi.sk/d/...", "host": "yadi.sk"}]}
"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

SITE = Path("_original/site")
CONTENT = Path("content")
OUT = Path("_original/downloads.json")
ARCHIVE = re.compile(r"\.(zip|rar|7z|tar|gz)$", re.I)
KINDS = ("cs", "css", "dota2", "skype")
# хосты, откуда стоит качать самому; остальное остаётся внешней ссылкой
HOSTS = ("yadi.sk", "disk.yandex", "dropbox", "drive.google", "cloud.mail", "turbo.to",
         "filedrop", "sendiga")


def keep(url):
    if url in ("", "#") or url.startswith("/"):
        return False
    host = urlparse(url).netloc.lower()
    return bool(host.startswith(HOSTS) or ARCHIVE.search(url))


def from_html():
    """Страницы лежат в _original/site — источник правды при переносе сайта."""
    from bs4 import BeautifulSoup        # нужен только здесь, --content работает без него

    items = []
    for html_file in sorted(SITE.rglob("*.html")):
        page = str(html_file.relative_to(SITE).with_suffix("")).replace("\\", "/")
        soup = BeautifulSoup(html_file.read_text(encoding="utf-8", errors="replace"), "html.parser")
        sound = soup.select_one(".sound") or soup
        for a in sound.select("a[href]"):
            url = a["href"].strip()
            if not keep(url):
                continue
            kind = next((k for k in a.get("class", []) if k in KINDS), "cs")
            yield {"page": page.removesuffix(".html"), "name": a.get_text(" ", strip=True),
                   "kind": kind, "url": url, "host": urlparse(url).netloc.lower() or "файл по прямой ссылке"}


def from_content():
    """Ссылки уже в front-matter: [[params.downloads]] kind/name/url.

    Разбирается регуляркой, а не tomllib: блоки идут подряд, а `+++` как разделитель
    front-matter в Hugo — не совсем TOML-документ в строгом смысле.
    """
    block = re.compile(r"\[\[params\.downloads\]\](.*?)(?=\[\[|\Z)", re.S)
    field = re.compile(r'(\w+)\s*=\s*"([^"]*)"')
    for md in sorted(CONTENT.rglob("index.md")):
        text = md.read_text(encoding="utf-8", errors="replace")
        parts = text.split("+++")
        if len(parts) < 3:
            continue
        page = md.parent.relative_to(CONTENT).as_posix()
        for body in block.findall(parts[1]):
            found = dict(field.findall(body))
            url = found.get("url", "").strip()
            if not keep(url):
                continue
            yield {"page": page, "name": found.get("name", ""),
                   "kind": found.get("kind", "cs"), "url": url,
                   "host": urlparse(url).netloc.lower() or "файл по прямой ссылке"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--content", action="store_true",
                    help="читать front-matter страниц content/, а не _original/site")
    args = ap.parse_args()

    pages, items, seen = set(), [], set()
    source = from_content() if args.content else from_html()
    for item in source:
        pages.add(item["page"])
        key = item["url"].split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        items.append(item)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    # пишем через временный файл: список читает работающая закачка, полусовой файл она
    # может увидеть посреди записи
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(OUT)

    print(f"страниц с ссылками: {len(pages)}, ссылок: {len(items)} -> {OUT}")
    for host, count in Counter(i["host"] for i in items).most_common():
        print(f"  {host:35} {count}")


if __name__ == "__main__":
    main()
