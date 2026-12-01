#!/usr/bin/env python3
"""Превращает скачанный html из _original/site/ в страницы Hugo в content/.

    python scripts/import_pages.py            # импортировать всё
    python scripts/import_pages.py --dry-run  # показать, что получилось бы

Для каждой страницы исходного сайта:
    _original/site/main/groot.html  ->  content/main/groot/index.md (+ photo.jpg рядом)

Что делает с содержимым:
  * берёт только <div class="content"> — шапка, футер, реклама и виджеты ВК в него не входят;
  * <h1> убрасывает: заголовок страница берёт из title;
  * у паков (.sound/.video) ссылки на архивы и ролики уезжают в front-matter,
    iframe youtube становится {{< video >}};
  * картинки переписываются на относительные (Hugo подставит адрес ресурса страницы);
  * остальной html конвертируется в markdown.
"""
import json
import os
import re
import sys
from pathlib import Path

from bs4 import BeautifulSoup
from markdownify import MarkdownConverter

SITE = Path("_original/site")
DOCS = Path("_original/docs.json")
CONTENT = Path("content")
START = "2021-01-28T06:29:24+03:00"
GROUPS = {
    "drugie-proekty": "Другие проекты",
    "poleznoe": "Полезное",
    "help": "Инструкции",
}
KINDS = ("cs", "css", "dota2", "skype")
YT = re.compile(r"youtube\.com/(?:embed|watch\?v=)([A-Za-z0-9_-]{6,})")

stats = {"pages": 0, "images": 0, "kept": [], "skipped": [], "notes": []}


def s(value):
    """TOML basic string: экранирование JSON для этого случая подходит."""
    return json.dumps(value.strip(), ensure_ascii=False)


class Converter(MarkdownConverter):
    """markdownify с настройками под наш html."""

    def convert_br(self, el, text, **kwargs):
        return "  \n"

    def convert_div(self, el, text, **kwargs):
        return "\n\n" + text + "\n\n"

    def convert_span(self, el, text, **kwargs):
        return text


def to_markdown(block):
    for tag in block.find_all(["script", "style", "ins", "noscript"]):
        tag.decompose()
    for img in block.find_all("img"):
        src = img.get("src", "")
        img["src"] = Path(src.split("?")[0]).name  # картинка лежит рядом со страницей
    text = Converter(heading_style="ATX", bullets="-", escape_asterisks=False,
                    escape_underscores=False, body_width=0).convert_soup(block)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip() + "\n"


def fm(packs_fields):
    """front-matter в TOML из списка (ключ, значение)."""
    out, tables = [], []
    for key, value in packs_fields:
        if isinstance(value, list):
            tables.append((key, value))
        elif isinstance(value, int):
            out.append(f"{key} = {value}")
        elif key == "date":
            out.append(f"{key} = {value}")  # TOML-дата без кавычек
        else:
            out.append(f"{key} = {s(value)}")
    for key, rows in tables:
        for row in rows:
            out.append("")
            out.append(f"[[params.{key}]]")
            for k, v in row.items():
                out.append(f"{k} = {v if isinstance(v, int) else s(v)}")
    return "+++\n" + "\n".join(out) + "\n+++\n\n"


def block_heading(block, fallback):
    """Забирает заголовок (<h2>/<h3>) перед блоком: его выводит шаблон, не текст страницы."""
    prev = block.find_previous(["h2", "h3"])
    if prev is None:
        return fallback
    title = prev.get_text(" ", strip=True) or fallback
    prev.decompose()
    return title


def youtube(iframe):
    """(id, start) из iframe src."""
    src = iframe.get("src", "")
    m = YT.search(src)
    if not m:
        return None, None
    t = re.search(r"[?&]t=(\d+)", src)
    return m.group(1), int(t.group(1)) if t else None


def parse_pack(page, html, meta):
    """Пак со звуками: .sound -> params.downloads, .video -> params.clips."""
    heading = h1(page)
    fields = [
        ("title", meta["title"] or heading or meta["path"].split("/")[-1]),
        ("date", START),
        ("weight", meta["weight"]),
    ]
    tagline = meta.get("tagline")
    if tagline:
        fields.append(("tagline", tagline))

    sound = page.select_one(".sound")
    if sound:
        seen, rows = set(), []
        for a in sound.select("a[href]"):
            href = a["href"]
            if href in ("#", "") or href in seen:
                continue
            seen.add(href)
            kind = next((k for k in a.get("class", []) if k in KINDS), "cs")
            rows.append({"kind": kind, "name": a.get_text(" ", strip=True), "url": href})
        if rows:
            fields.append(("downloads", rows))
        else:
            stats["notes"].append(f"{meta['path']}: .sound пуст")
        block_heading(sound, "Скачать звуки")
        sound.decompose()

    # фото паку рендерит шаблон страницы, в тексте его быть не должно
    for img in page.select("img.photo"):
        img.decompose()

    blocks = []
    for video in page.select(".video"):
        rows = []
        title = block_heading(video, "Видео")
        for iframe in video.select("iframe"):
            vid, start = youtube(iframe)
            if vid:
                row = {"title": title, "id": vid}
                if start:
                    row["start"] = start
                rows.append(row)
            iframe.decompose()
        blocks.extend(rows)
        video.decompose()
    if blocks:
        fields.append(("clips", blocks))

    desc = first_paragraph(page)
    if desc:
        fields.append(("description", desc))
    return fields


def parse_page(page, meta):
    # <h1> забираем всегда: его выводит шаблон страницы из front-matter
    heading = h1(page)
    fields = [
        ("title", meta["title"] or heading or meta["path"].split("/")[-1]),
        ("date", START),
        ("weight", meta["weight"]),
    ]
    desc = first_paragraph(page)
    if desc:
        fields.append(("description", desc))
    return fields


def h1(page):
    el = page.find("h1")
    if el:
        text = el.get_text(" ", strip=True)
        el.decompose()
        return text
    return ""


def first_paragraph(page):
    p = page.find("p")
    if not p:
        return ""
    text = p.get_text(" ", strip=True)
    return text[:200]


def clean_body(page):
    for sel in (".vk", ".ad", ".social", ".choose", ".header-wrap", ".footer-wrap"):
        for el in page.select(sel):
            el.decompose()
    for iframe in page.find_all("iframe"):
        vid, start = youtube(iframe)
        if vid:
            iframe.replace_with(BeautifulSoup(
                f'<p>{{{{< video id="{vid}"' + (f' start="{start}"' if start else "") + " >}}</p>",
                "html.parser"))
        else:
            note = iframe.get("src", "iframe")
            iframe.replace_with(BeautifulSoup(f"<p>(внешний виджет: {note})</p>", "html.parser"))


def write_doc(path, fields, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(fm(fields) + body, encoding="utf-8")
    stats["pages"] += 1


def copy_images(src_dir, dst_dir):
    """Кладёт картинки из архива в бандл страницы.

    Если что-то добавилась, трогает index.md: Hugo держит в кэше список ресурсов бандла, и
    картинка, приехавшая позже страницы, без этого на собранных страницах не появляется.
    """
    if not src_dir.is_dir():
        return False
    added = False
    for img in sorted(src_dir.iterdir()):
        if img.suffix.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
            continue
        dst = dst_dir / img.name
        if dst.exists() and dst.stat().st_size == img.stat().st_size:
            continue        # не перезаписываем зря — Hugo иначе перенарезает миниатюру
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(img.read_bytes())
        stats["images"] += 1
        added = True
    if added and (dst_dir / "index.md").exists():
        os.utime(dst_dir / "index.md", None)
    return added


def main():
    dry = "--dry-run" in sys.argv
    # --force перезаписывает уже перенесённые страницы; без него существующие остаются как есть
    force = "--force" in sys.argv
    docs = json.loads(DOCS.read_text(encoding="utf-8"))
    items = [{**p, "weight": 10 * i, "pack": True} for i, p in enumerate(docs["packs"])]
    items += [{**p, "weight": 10 * i, "pack": False} for i, p in enumerate(docs["pages"])]
    index = []

    for meta in items:
        path = meta["path"]
        target = CONTENT / path / "index.md"
        html_file = SITE / (path + ".html")
        if not html_file.exists():
            stats["skipped"].append(path)
            continue
        if target.exists() and not force:
            stats["kept"].append(path)
            # Текст страницы не трогаем, а картинки, приехшие позже, докладываем:
            # иначе пак, импортированный без фото, так и останется без фото.
            copy_images(SITE / path, CONTENT / path)
            index.append({"path": path, "pack": meta["pack"],
                          "title": meta["title"] or path.split("/")[-1]})
            continue
        html = BeautifulSoup(html_file.read_text(encoding="utf-8", errors="replace"), "html.parser")
        page = html.select_one(".content")
        if page is None:
            stats["skipped"].append(path + " (нет .content)")
            continue
        fields = parse_pack(page, html, meta) if meta["pack"] else parse_page(page, meta)
        clean_body(page)
        body = to_markdown(page)
        if not dry:
            write_doc(target, fields, body)
            copy_images(SITE / path, CONTENT / path)
        index.append({"path": path, "pack": meta["pack"], "title": dict(fields)["title"]})

    if dry:
        for it in index[:12]:
            print(f"{'пак' if it['pack'] else 'стр'}  {it['path']:45} {it['title']}")
    if not dry:
        write_menu(docs, index)
    print(f"готово: страниц {stats['pages']}, картинок {stats['images']}, "
          f"уже было {len(stats['kept'])}, пропущено {len(stats['skipped'])}")
    for line in sorted(set(stats["skipped"])):
        print("  пропущен:", line)
    for line in sorted(set(stats["notes"])):
        print("  внимание:", line)


def write_menu(docs, index):
    """data/menu.yml по исходному меню: у чего есть страница — ссылка, у остального — stub."""
    done = {it["path"] for it in index}
    lines = ["# Выпадающее меню шапки: порядок в файле = порядок на сайте.",
             "# Сгенерировано scripts/import_pages.py по меню исходного сайта.",
             "# stub — страница ещё не перенесена, пункт показывается без ссылки.", ""]
    order, items = [], {}
    for meta in docs["pages"]:
        section = meta["path"].split("/")[0]
        if section not in GROUPS:
            continue
        if section not in order:
            order.append(section)
            items[section] = []
        items[section].append(meta)
    for section in order:
        lines += ["", f"- name: {GROUPS[section]}", f"  section: {section}", "  items:"]
        for meta in items[section]:
            lines.append(f"    - name: {json.dumps(meta['title'], ensure_ascii=False)}")
            if meta["path"] in done:
                lines.append(f"      url: /{meta['path']}/")
            else:
                lines.append(f"      stub: /{meta['path']}/")
    Path("data").mkdir(exist_ok=True)
    Path("data/menu.yml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"меню: data/menu.yml ({sum(len(items[s]) for s in order)} пунктов)")


if __name__ == "__main__":
    main()
