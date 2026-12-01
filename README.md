# Ракование — копия на Hugo

Статическая версия сайта [rakovanie.ru](https://rakovanie.ru/) (снимок 28.01.2021 из
[Wayback Machine](https://web.archive.org/web/20210128062924/https://rakovanie.ru/)),
перенесённая на генератор статических страниц [Hugo](https://gohugo.io/).

Вёрстка, цвета и картинки оставлены как в оригинале; убрано всё, что тянулось извне или
мешало жить:

| В оригинале | Стало |
|---|---|
| jQuery + jquery.lazyload для карточек | Нативный `loading="lazy"`, миниатюры режет Hugo (`.Fill "160x160"`) |
| Два iframe-виджета группы ВКонтакте (`/includes/vk.php`) | Обычные ссылки на паблики, `layouts/partials/social.html` |
| Три блока Google AdSense | Вырезаны |
| `iframe` с youtube.com/embed | Превью-ссылка без встраивания и без JS, `{{< video >}}`; карточка рисуется CSS-ом, `youtubeThumbs = true` возвращает картинки с `i.ytimg.com` |
| PHP-шаблон на сервере | Hugo-шаблоны, на выходе только статика |
| Меню на 20+ ссылок, ведущие в никуда | Тот же список в `data/menu.yml`; не перенесённые страницы помечены `stub: true` и рендерятся без ссылки |

## Как запускать

Всё, что нужно знать: **`scripts\run.ps1` — единственная точка входа.** Скрипты друг друга
не вызывают, порядок шагов описан один раз в нём. Запускать можно из любого каталога
(корень находится сам).

```powershell
powershell -File scripts\run.ps1                  # один полный проход: страницы -> картинки -> звуки -> сборка
powershell -File scripts\run.ps1 -What images     # только докачать картинки
powershell -File scripts\run.ps1 -What sounds     # только докачать архивы звуков
powershell -File scripts\run.ps1 -What build      # только перенести в content/ и собрать
powershell -File scripts\run.ps1 -Background      # разложить долгие закачки по фонам и уйти
powershell -File scripts\status.ps1               # что докачано, чего не хватает, кто жив
```

Проход можно прерывать и запускать сколько угодно раз: уже скачанное пропускается, начатое
продолжается (`*.part` и докачка по Range). `--rounds`/`--pause` в `run.ps1` (`-Rounds`,
`-Pause`) — сколько кругов сделать и сколько ждать между ними, если архив отвечает 503-ми.

Hugo и сборка:

```sh
hugo --gc              # собрать в public/
hugo server -D         # локальный сервер. полезно с --disableFastRender:
                       # Hugo кэширует список файлов бандла, и картинка, приехавшая
                       # позже index.md, без этого флага не появится до перезапуска
```

Hugo не входит в репозиторий. Локально он лежит в `tools/hugo/hugo.exe`
(в `.gitignore`), ставится обычно через `winget install Hugo.Hugo.Extended`.

Если нужен ручной прогон по шагам (тот же порядок, что в `run.ps1`):

```sh
python scripts/collect_list.py            # 1. список страниц (_original/docs.json)
python scripts/fetch_site.py pages        # 2. html всех страниц
python scripts/fetch_site.py cdx          # 3. индекс архива: какие картинки лежат и по каким снимкам
python scripts/fetch_site.py assets       # 4. сами картинки
python scripts/missing_images.py --mark   # 5. чего в архиве нет — вычесть из задания
python scripts/import_pages.py            # 6. -> content/ + data/menu.yml
hugo --gc
```

## Структура

```
hugo.toml                 baseURL, param-ы, соцсети
data/menu.yml             выпадающие меню шапки (оригинальный порядок)
content/
  _index.md               главная = сетка паков
  main/<slug>/index.md    пак со звуками (бандл: текст + photo.jpg)
  poleznoe/…              текстовые страницы
  help/<slug>/index.md    инструкции со скриншотами (тоже бандл)
layouts/
  _default/baseof.html    каркас страницы
  index.html              главная
  main/list.html          сетка паков
  main/single.html        страница пака: фото, текст, архивы, видео
  _default/{single,list}.html  обычные страницы и списки
  partials/               head, header (меню), choose (сетка), social, footer, video
  shortcodes/video.html   {{< video id="…" title="…" start="520" >}}
static/
  images/                 фон, лого, иконки меню и кнопок «Скачать»
assets/
  styles/{class,style,choose}.css   css отдаётся с хэшем в имени (head.html), поэтому
                                    правка стилей не упирается в кэш браузера
_original/                исходники из архива (качаются scripts/, в git не нужны)
sounds/                   архивы звуков с яндекс.диска (в git не нужны)
scripts/
  run.ps1                 точка входа: порядок шагов и фоновые закачки
  collect_list.py         список страниц из сохранённой главной
  fetch_site.py           качает html и картинки из Wayback Machine (+ `cdx` — индекс снимков)
  import_pages.py         превращает html в страницы Hugo + перегенерирует data/menu.yml
  collect_downloads.py    собирает ссылки на архивы звуков из скачанных страниц
  fetch_sounds.py         качает эти архивы с яндекс.диска с докачкой
  release_sounds.py       доливает их в GitHub Releases и пишет data/soundsgh.json
  refresh.ps1             каждые N минут: импорт + data/sounds.yml + сборка
  check_photos.py         сверяет картинки в бандлах с тем, что вышло в public/
  missing_images.py       каких картинок не хватает и есть ли они в архиве вовсе
  status.ps1              одной строкой: что докачано, чего не хватает, кто жив
.github/workflows/
  deploy-pages.yml        сборка Hugo и публикация на GitHub Pages
  sounds-release.yml      ручной прогон: звуки с яндекс.диска -> релиз `sounds`
```

## Перенос оставшихся страниц

Порядок шагов — в `scripts/run.ps1` (см. «Как запускать»); ниже — только то, зачем он такой.

Шаг с индексом (CDX) — не украшение: `<img>` находятся только в скачанном html, поэтому без
него не доезжают скриншоты инструкций и фото паков, чью страницу ещё не скачали. Плюс у
каждого файла в архиве свой снимок: `main/134-ded-bom-bom/photo.jpg` отдаётся, например,
только по `20141223160918`, а на «наш» снимок отвечает 404. Известный из индекса адрес
пробуется первым, остальные — как запасные.

Archive.org режет частые обращения: до него доходит меньше половины соединений, а на
существующий снимок он иногда отвечает 404. Поэтому `fetch_site.py` качает в один поток,
транспорт — `curl` (он долбится упорнее, чем `urllib`), с паузами, ретраями и несколькими
раундами (`--rounds 12 --pause 120`); прерванный процесс можно запускать повторно —
скачанное он пропускает. Один и тот же файл в архиве может лежать только под одной из форм
адреса (`id_`, `im_`, «ближайший снимок года»), поэтому на каждый файл их пробуется
несколько. Что не скачалось — лежит в `_original/fetch-*.log.json`, а в меню такие страницы
остаются пунктами без ссылки (`stub`).

Пока закачка идёт, `scripts/refresh.ps1` может сам перегонять новое в `content/` и
пересобирать сайт:

```sh
powershell -File scripts/refresh.ps1 -Rounds 40 -Every 300
```

## Звуки с яндекс.диска

Почти все ссылки на архивы ведут на публичные шары `yadi.sk` (сейчас их ~1000, и список
растёт вместе с вебархивом). Они читаются через `cloud-api.yandex.net` **без авторизации**,
а отдача файлов поддерживает `Range`, так что `scripts/fetch_sounds.py` умеет докачиваться:

```sh
python scripts/collect_downloads.py          # ссылки -> _original/downloads.json
python scripts/collect_downloads.py --content  # то же, но из front-matter content/ (где нет _original/)
python scripts/fetch_sounds.py meta          # что там лежит и сколько весит
python scripts/fetch_sounds.py get           # качать в sounds/<страница>/<имя>
python scripts/fetch_sounds.py get --budget 600 --bwlimit 500000
python scripts/fetch_sounds.py get --rounds 8 --round-pause 240   # не перезапуская, ловить новые ссылки
python scripts/fetch_sounds.py report        # скачано / не докачано / недоступно
```

- Файл пишется в `.part`, при обрыве продолжает с того же байта; запуск можно прерывать.
- Размер и `md5` берутся из метаданных яндекса и сверяются после скачки (`--fast` — без `md5`).
- `--budget` ограничивает время одного запуска, `--bwlimit` — скорость, `--pause` — частоту
  запросов к api. Прогресс в `_original/sounds-state.json`.
- Ссылки, которые яндекс отдаёт как 404/410 (пак удалён), помечаются `gone` и больше не
  пробуются; в меню/на странице такие архивы стоит оставить внешней ссылкой.

rclone (`winget install Rclone.Rclone`) для этих ссылок напрямую бесполезен: `yandex`
бэкенд — это WebDAV своего диска, публичных шар он не видит, а «Вынуть на мой диск»
съело бы квоту диска. Он пригодится как запасной путь, если анонимный api начнёт лимитить:
тогда расшаренные папки копируются на диск (`/v1/disk/resources/copy-to-my-disk`, нужен
OAuth-токен) и забираются уже им — `rclone copy yandisk:Rakovanie sounds --transfers 1
--bwlimit 500k`, где докачка есть из коробки.

## Локальные копии архивов

`python scripts/fetch_sounds.py links` пишет `data/sounds.yml`: ключ — адрес из
`[[params.downloads]]`, значение — путь к скачанному файлу, его размер и контрольная сумма.
`layouts/main/single.html` по нему меняет кнопку: если архив скачан, она ведёт на
`/sounds/<страница>/<файл>` и подписывает размер, а рядом появляется мелкая ссылка
«оригинал на Яндекс.Диске». Чего ещё нет — кнопка остаётся внешней. `links` только читает
состояние, так что его можно гонять параллельно с `get`.

Чтобы `/sounds/...` отдавались, каталог должен быть доступен по этому пути на сервере, а не
внутри сборки:

```nginx
server {
    root /путь/до/rakovanie/public;
    location /sounds/ { alias /путь/до/rakovanie/sounds/; }   # архивы не попадают в public/
}
```

В `public/` архивы при этом не копируются, и это правильно. Проверено на ссылке в `public`
(`mklink /J public\sounds sounds`): `hugo --gc` через неё ничего не удаляет, так что для
локальной проверки так сделать можно. А вот ссылка внутри `static/` не работает — сборка
спотыкается об неё: `error copying static files: read ...\static\sounds: Incorrect function`.
Без раздачи локальные ссылки дают 404, ссылка на оригинал работает в любом случае.

Для локальной проверки удобно раздать собранное чем-то, что умеет `alias`, например Caddy:

```
:8080 {
    root * public
    handle /sounds/* { root * /путь/до/rakovanie; file_server }
}
```

## Публикация на GitHub Pages

В `.github/workflows/` два workflow:

| workflow | когда запускается | что делает |
|---|---|---|
| `deploy-pages` | push в `main` | собирает Hugo и выкладывает `public/` на Pages |
| `sounds-release` | вручную (Actions → Run workflow) | качает архивы звуков и доливает их в релиз `sounds` |

Ничего включать не нужно: `configure-pages` запускается с `enablement: true` и сам создаёт
сайт Pages с источником «GitHub Actions» (для этого у workflow есть `id-token: write`).
Если решите включить вручную — Settings → Pages → Build and deployment → Source: GitHub
Actions.

Одно руками всё же понадобится, и это права workflow: в **Settings → Actions → General →
Workflow permissions** выбрать **Read and write permissions**. Пока там «Read repository
contents», сборка падает на первых секундах с
`Resource not accessible by integration … create-a-apiname-pages-site`, а `sounds-release`
не сможет писать в релиз.

`baseURL` править не надо: `actions/configure-pages` подставляет адрес сайта при сборке, так
что один и тот же коммит годится и для `systemdfan.github.io/rakovanie.ru/`, и для своего
домена. Домен подключается там же, Settings → Pages → Custom domain, плюс `CNAME` или
A-записи у регистратора; в адресе подкаталога не будет, репозиторий для домена менять не
нужно — custom domain вешается на любой проектный репозиторий.

### Звуки на Pages

Архивы в git не лежат (гигабайты), раздать `/sounds/` на Pages нечем. Поэтому копии уезжают
в один релиз [`sounds`](https://github.com/systemdfan/rakovanie.ru/releases/tag/sounds), и
кнопки на Pages ведут в него. Источник выбирает параметр `soundsource`:

| сборка | `soundsource` | кнопка ведёт |
|---|---|---|
| локальная | `local` (значение в `hugo.toml`) | `/sounds/<страница>/<файл>` |
| на Pages | `github` — ставит workflow через `HUGO_PARAMS_SOUNDSOURCE` | `…/releases/download/sounds/<ассет>` |

Соответствия пишет `python scripts/release_sounds.py` в `data/soundsgh.json`. Имя ассета —
путь к файлу, свёрнутый в одну строку: `sounds/main/groot/grut.rar` →
`main--groot--grut.rar` (разделитель — двойной дефис, кириллица транслитерируется, пробелы
становятся подчёркиванием). В список попадает только то, что на релизе действительно лежит,
поэтому битых кнопок не бывает: незакаченное страница по-прежнему отдаёт ссылкой на
Яндекс.Диск.

Запуск: Actions → «sounds to releases» → Run workflow. Два поля — сколько кругов закачки
сделать и сколько ассетов залить за прогон (0 — сколько успеет). Первый прогон забирает
основную массу (~7 ГБ), следующие доливают недостающее: скрипт спрашивает у api, какие
ассеты уже есть, и повторять загрузку не станет. `data/soundsgh.json` workflow коммитит
обратно в `main`, а push в `main` дёргает `deploy-pages` — кнопки обновляются сами.

Лимиты GitHub тут нам не мешают: на ассет разрешено 2 ГиБ, у самого большого архива 87 МБ;
объём релизов не лимитирован. Если с раннера яндекс начнёт отказывать (анонимный api может
не любить датацентровые IP), то же самое делается дома:

```powershell
python scripts/fetch_sounds.py get --rounds 4
$env:GITHUB_TOKEN = "токен с правом contents: write"
python scripts/release_sounds.py --limit 200      # порциями, чтобы прерванный запуск был не страшен
```

## Как добавить пак со звуками

```sh
hugo new --kind sound main/groot/index.md
```

Получится бандл `content/main/groot/`: `index.md` + `photo.jpg` (картинку надо положить
самую, Hugo сам нарежет из неё 160×160 для карточки и 250 px для страницы). В фронт-матере:

- `title` — имя паку, `tagline` — подпись под карточкой в сетке;
- `weight` — порядок в сетке (меньше — левее);
- `[[params.downloads]]` — архивы, `kind` задаёт иконку: `cs`, `css`, `dota2`, `skype`;
- `[[params.clips]]` — ролики (`id` — id видео на YouTube, `start` — секунда).

Ключ называется `clips`, а не `videos`: Hugo резервирует `params.videos` за встроенным
Open Graph шаблоном.

Страница-инструкция — обычный `.md` (или бандл, если нужны скриншоты рядом); картинки в
тексте пишутся как обычно, `![подпись](photo.png)`, Hugo сам подставит адрес ресурса страницы.

Новый пункт меню — строка в `data/menu.yml`. Если `url` ведёт на несуществующую страницу,
Hugo при сборке напечатает предупреждение; когда страницу перенесёте, у пункта убирается
`stub: true`.

## Замечания

- Картинка, приехавшая **позже** страницы, Hugo сама по себе не замечает: список ресурсов
  бандла сидит в кэше, и пока не изменится `.md`, на собранной странице картинки не будет.
  `import_pages.py` поэтому трогает `index.md`, когда доложил файл, а `hugo server` лучше
  держать с `--disableFastRender`.
- Шрифт Lobster для заголовков грузится с Google Fonts, как в оригинале. Отключается
  `googleFonts = false` в `hugo.toml` (заголовки станут обычным Georgia).
- Превью роликов по умолчанию нарисованы CSS-ом, внешних запросов нет. `youtubeThumbs = true`
  в `hugo.toml` вернёт картинки-минималки с `i.ytimg.com`.
- Вёрстка, как и в оригинале, рассчитана на 980 px и на узком экране листается по
  горизонтали; адаптивность — отдельная задача.
- Скриншоты инструкции CS:GO (`photo.png` … `photo25.jpg`) перенесутся вместе со страницами
  `help/*`: `fetch_site.py` качает паки, а потом остальные страницы списка, а `assets`
  подбирает картинки по уже скачанному html.
- Половина паков меню (`drugie-proekty/*`) — страницы чужих проектов; они в списке на
  закачку, а пока в меню показаны как `stub`, то есть текстом без ссылки.
