"""Сверяет скачанные картинки с тем, что реально попало на собранные страницы.

    python scripts/check_photos.py [корень проекта]

Нужно потому, что картинка может лежать в бандле (`content/main/<slug>/photo.jpg`), но не
появляться на странице: Hugo держит в кэше список ресурсов бандла, и пока не изменится
`index.md`, новой картинки в собранном html не будет. Скрипт показывает ровно эти случаи.
"""
import sys
from pathlib import Path

root = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
IMG = (".jpg", ".jpeg", ".png", ".gif", ".webp")
total = 0
for section in ("main", "help", "poleznoe"):
    con, pub = root / "content" / section, root / "public" / section
    if not con.is_dir():
        continue
    empty, missing = [], []
    for d in sorted(p for p in con.rglob("*") if p.is_dir()):
        if not any(p.suffix.lower() in IMG for p in d.iterdir()):
            continue
        total += 1
        html = pub / d.relative_to(con) / "index.html"
        if not html.exists():
            empty.append(str(d.relative_to(con)))
            continue
        body = html.read_text(encoding="utf-8", errors="replace")
        if "<img" not in body:
            missing.append(str(d.relative_to(con)))
    print(f"{section:9}: бандлов с картинкой, собрано без картинки {len(missing)}, "
          f"нет собранной страницы {len(empty)}")
    for name in missing[:10]:
        print(f"    без картинки: {section}/{name}")
    for name in empty[:5]:
        print(f"    не собрано:   {section}/{name}")

home = (root / "public" / "index.html")
if home.exists():
    print(f"главная: карточек с <img — {home.read_text(encoding='utf-8', errors='replace').count('<img')}")
print(f"итого бандлов с картинками: {total}")
if total:
    print("если «без картинки» != 0 — троньте index.md этих бандлов (см. README, про кэш ресурсов)")
