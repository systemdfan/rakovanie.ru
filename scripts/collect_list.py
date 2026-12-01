#!/usr/bin/env python3
"""Собирает список страниц ракования из сохранённой главной страницы.

На выходе docs.json: { "packs": [{path,title,tagline}], "pages": [{path,menu}] }
Источник — снимок главной https://rakovanie.ru/ от 28.01.2021 (_original/index.html):
в сетке .choose перечислены все паки, в .menu — остальные разделы.
"""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

SRC = Path(sys.argv[1] if len(sys.argv) > 1 else "_original/index.html")
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "_original/docs.json")


class Parser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.packs = []      # карточки паков со звуками
        self.pages = []      # ссылки меню: help/poleznoe/drugie-proekty
        self._href = None
        self._buf = []
        self._in_item = 0
        self._item = None
        self._field = None
        self._menu = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "")
        if tag == "a" and "item" in cls.split() and "choose" not in cls.split():
            self._item = {"path": a.get("href", ""), "title": "", "tagline": ""}
            self._in_item = 1
        elif tag == "a" and a.get("href"):
            href = a.get("href")
            if re.match(r"^(https?:)?/?(main|help|poleznoe|drugie-proekty)/", href):
                self._href = href
                self._buf = []
        elif self._item and tag == "b":
            self._field = "title"
        elif self._item and tag == "i":
            self._field = "tagline"
        elif tag == "li" and "parent" in cls.split():
            self._field = "menu"
            self._buf = []

    def handle_endtag(self, tag):
        if self._item and tag == "a":
            self.packs.append(self._item)
            self._item = None
            self._field = None
        elif tag in ("b", "i") and self._item:
            self._field = None
        elif self._href and tag == "a":
            self.pages.append({"path": self._href, "title": text(self._buf)})
            self._href = None
        elif tag == "span" and self._field == "menu":
            self._menu = text(self._buf)
            self._field = None

    def handle_data(self, data):
        if self._item and self._field in ("title", "tagline"):
            self._item[self._field] += data
        elif self._href:
            self._buf.append(data)
        elif self._field == "menu":
            self._buf.append(data)


def text(buf):
    return " ".join("".join(buf).split())


def norm(path):
    path = re.sub(r"^(https?://(www\.)?rakovanie\.ru)?", "", path)
    path = path.strip("/")
    return path


def main():
    p = Parser()
    p.feed(SRC.read_text(encoding="utf-8", errors="replace"))

    packs, seen = [], set()
    for it in p.packs:
        path = norm(it["path"])
        if not path or path in seen:
            continue
        seen.add(path)
        packs.append({"path": path, "title": it["title"], "tagline": it["tagline"]})

    pages, seenp = [], set()
    for it in p.pages:
        path = norm(it["path"])
        if path.startswith("main/") or not path or path in seenp:
            continue
        seenp.add(path)
        pages.append({"path": path, "title": it["title"]})

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"packs": packs, "pages": pages}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"паков: {len(packs)}, страниц меню: {len(pages)} -> {OUT}")


if __name__ == "__main__":
    main()
