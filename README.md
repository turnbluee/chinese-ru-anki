# Китайский МФТИ A1 — колоды Anki

[![CI](https://github.com/turnbluee/chinese-ru-anki/actions/workflows/ci.yml/badge.svg)](https://github.com/turnbluee/chinese-ru-anki/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/turnbluee/chinese-ru-anki)](https://github.com/turnbluee/chinese-ru-anki/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Офлайн-колоды Anki по учебнику китайского языка МФТИ (уроки 1–6: **303 слова** с озвучкой и **135 ключей**, всего **438 записей / 876 карточек**).

Собрано генератором [hanzi-anki](https://github.com/turnbluee/hanzi-anki). Собрать собственную колоду по любому словарю можно прямо в браузере в **[hanzi-anki Studio](https://turnbluee.github.io/hanzi-anki/)** или через CLI.

---

## Быстрая установка для студентов

Собирать ничего не нужно: готовые файлы `.apkg` лежат в папке [`decks/`](decks/) и в [релизах](https://github.com/turnbluee/chinese-ru-anki/releases). Скачайте нужный файл (кнопка «Download raw file» на странице файла) и откройте его в Anki Desktop, AnkiDroid или AnkiMobile.

```text
Китайский МФТИ A1
├── Письмо
│   ├── Слова::Урок 1…6
│   └── Ключи::Урок 1…6
└── Перевод
    ├── Слова::Урок 1…6
    └── Ключи::Урок 1…6
```

| Файл | Что внутри |
|---|---|
| `decks/chinese-ru.apkg` | весь курс целиком: все 303 слова и 135 ключей |
| `decks/chinese-ru-lesson-NN.apkg` | слова одного урока в обеих ветках |
| `decks/chinese-ru-radicals-lesson-NN.apkg` | ключи одного урока в обеих ветках |

Пакеты можно импортировать в любом сочетании и повторно: уже импортированные карточки обновятся, а не задвоятся.

---

## Как работают карточки

- **«Письмо» (русский → китайский):** написать иероглифы от руки (мышью, пальцем или стилусом) и ввести pinyin с цифрами тонов. Кнопка «Стереть» очищает квадраты, «Следующая черта» подсвечивает одну забытую черту, «Подсказка» показывает pinyin и порядок черт.
- **«Перевод» (китайский → русский):** ввести перевод и pinyin. Рядом через «│» показываются печатное и рукописное начертания (`KaiTi`).
- На всех ключах есть подпись `ключ`, на словах — без лишних меток.
- Кнопка «Проверить» при полностью правильном ответе сразу открывает оборот карточки; при ошибке показывает, где именно неточность. На ПК раскладка переключается автоматически; на телефоне `Enter` («Далее») переносит фокус из поля перевода в `Pinyin`, а `Enter` («Готово») в `Pinyin` запускает проверку.
- На обороте pinyin показан и с диакритикой, и в числовом виде (`nǐ hǎo · ni3hao3`), есть кнопка «Порядок черт» и локальная озвучка (на ПК повтор аудио — клавиша **F8**).
- Оценку Anki (Again / Hard / Good / Easy) вы всегда выбираете вручную.

### Формат ввода Pinyin

Только цифры тонов, строчными буквами, без пробелов:

```text
ni3  zhi1dao4  xue2sheng0  ke3'ai4  lv3xing2  zhe4r  zher4
```

- нейтральный тон — `0` (не `5`);
- `ü` принимается как `v`, `ü` или `u:`;
- эрхуа принимается в обеих формах (`zhe4r` и `zher4` → `zhèr`).

---

## Обновления колоды

Версия установленной колоды написана мелко внизу оборота любой карточки (`колода v2.0.1`). Чтобы обновить колоду, просто импортируйте свежий `decks/chinese-ru.apkg`: прогресс и расписание сохранятся, обновятся только карточки и оформление. Не переименовывайте подколоды уроков в Anki.

---

## Частые вопросы

- **В AnkiDroid не появляется клавиатура в полях ответа:** включите «Настройки → Расширенные → Type answer into the card» и выключите «Disable typing in answer».
- **В AnkiDroid не реагирует «Проверить»:** обновите AnkiDroid до 2.24 или новее.
- **После импорта часть оформления осталась старой:** полностью закройте AnkiDroid и откройте снова; в Anki Desktop при ручных правках шаблона выберите «Update note types: Always».

---

## Доработка курса и добавление уроков 7+

Для пересборки колоды нужен только Python 3.11+ и установленный генератор [hanzi-anki](https://github.com/turnbluee/hanzi-anki):

```bash
git clone https://github.com/turnbluee/chinese-ru-anki.git
cd chinese-ru-anki
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
make install
make bootstrap-audio             # извлечь 303 готовые озвучки из decks/chinese-ru.apkg
make validate
make build
make test
```

Новые слова и ключи добавляются в [`cards.tsv`](cards.tsv) (сохраняйте стабильные `uid` для существующих записей!), а имена новых погрупповых пакетов — в `[layout.package_names]` файла [`course.toml`](course.toml).

Код и материалы репозитория распространяются под лицензией [MIT](LICENSE). Информация о лицензиях шрифта KaiTi — в [assets/fonts/README.md](assets/fonts/README.md).
