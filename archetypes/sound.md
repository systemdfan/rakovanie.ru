+++
title = "{{ replace .File.ContentBaseName "-" " " | title }}"
date = {{ .Date }}
draft = true

# Подпись под карточкой в общей сетке
tagline = ""

# Фото паку кладём рядом с этим файлом и называем photo.jpg (или photo.png)

# Архивы со звуками. kind — картинка-иконка: cs, css, dota2, skype
[[params.downloads]]
name = "Скачать для CS: Source"
kind = "css"
url = ""

# [[params.downloads]]
# name = "Скачать для CS: 1.6"
# kind = "cs"
# url = ""

# [[params.downloads]]
# name = "Скачать для Dota 2 и CS:GO"
# kind = "dota2"
# url = ""

# [[params.downloads]]
# name = "Скачать для Skype"
# kind = "skype"
# url = ""

# Видеоролики: title — заголовок блока, id — id ролика на YouTube, start — с какой секунды.
# Ключ назван clips, а не videos: Hugo резервирует params.videos за встроенным og-шаблоном.
[[params.clips]]
title = "Видео-оригинал"
id = ""

# [[params.clips]]
# title = "Видео Гринча"
# id = ""
+++
