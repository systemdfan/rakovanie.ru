"""Показывает, каких картинок не хватает и что про них знает индекс архива.

    python scripts/missing_images.py

Сравнивает три списка: картинки, на которые ссылается скачанный html; адреса из CDX-индекса
(_original/cdx-imgs.json); и то, что реально лежит в _original/site. Полезен в самом конце
переноса: отвечает на вопрос «не качается» — «архив этого не сохранял» или «руки не дошли».
"""
import json
import re
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SITE = Path("_original/site")
INDEX = Path("_original/cdx-imgs.json")
IMG = (".jpg", ".jpeg", ".png", ".gif", ".webp")

index = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else {}

wanted = {}
for html in sorted(SITE.rglob("*.html")):
    base = html.relative_to(SITE).with_suffix("").as_posix()
    body = html.read_text(encoding="utf-8", errors="replace")
    for src in re.findall(r"""<img[^>]+src=["']([^"']+)["']""", body):
        if src.startswith(("http", "//", "data:")) or "/_static/" in src:
            continue
        path = f"{base}/{src.lstrip('/')}"
        if Path(path).suffix.lower() in IMG:
            wanted.setdefault(path, []).append(base)

missing = sorted(p for p in wanted if not (SITE / p).exists())
print(f"ссылок на картинки: {len(wanted)}, нет на диске: {len(missing)}")
for path in missing:
    mark = "есть снимок " + index[path]["ts"] if path in index else "нет в индексе архива"
    print(f"  {path:52} {mark}")

extra = sorted(p for p in index if not (SITE / p).exists() and p not in wanted)
if extra:
    print(f"\nесть в индексе, но на страницы не ссылается: {len(extra)}")
    for path in extra[:20]:
        print(f"  {path}  ({index[path]['ts']})")
