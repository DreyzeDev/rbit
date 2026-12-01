<div align="center">

<img src="docs/assets/banner.svg" alt="rbit — Next-Gen Terminal AI Coding Agent" width="100%"/>

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Textual](https://img.shields.io/badge/TUI-Textual%208.x-fab283?style=flat-square)](https://textual.textualize.io/)
[![License](https://img.shields.io/badge/License-MIT-7fd88f?style=flat-square)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-5c9cf5?style=flat-square)](#)
[![Tests](https://img.shields.io/badge/tests-pytest%201100%2B%20passing-7fd88f?style=flat-square)](tests)
[![CI](https://github.com/DreyzeDev/rbit/actions/workflows/ci.yml/badge.svg)](https://github.com/DreyzeDev/rbit/actions/workflows/ci.yml)

**Автономный полноэкранный AI-агент для терминала** — редактирует код, ищет по проекту, выполняет команды, хранит память проекта и откатывает время без Git.

</div>

**Сайт:** https://dreyzedev.github.io/rbit/ · **Документация:** https://dreyzedev.github.io/rbit/docs/

---

## Снимки интерфейса

<div align="center">

<table>
<tr>
<td align="center"><sub><b>Старт</b> — центрированный экран</sub></td>
<td align="center"><sub><b>Сессия</b> — текст и инструменты по порядку, цветной diff</sub></td>
<td align="center"><sub><b>Вопрос агента</b> — выбор цифрой 1–9</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/home.svg" alt="Home View" width="320px"/></td>
<td><img src="docs/screenshots/session.svg" alt="Agent Session" width="320px"/></td>
<td><img src="docs/screenshots/question.svg" alt="Agent question" width="320px"/></td>
</tr>
<tr>
<td align="center"><sub><b>Подтверждение</b> — что именно будет выполнено</sub></td>
<td align="center"><sub><b>Планы файлами</b> — <code>/plans</code></sub></td>
<td align="center"><sub><b>Слэш-меню</b> — команды и описания</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/permission.svg" alt="Permission dialog" width="320px"/></td>
<td><img src="docs/screenshots/plans.svg" alt="Plans as files" width="320px"/></td>
<td><img src="docs/screenshots/slash.svg" alt="Slash menu" width="320px"/></td>
</tr>
<tr>
<td align="center"><sub><b>Ctrl+P</b> — палитра команд</sub></td>
<td align="center"><sub><b>F2</b> — выбор модели</sub></td>
<td align="center"><sub><b>Diff</b> — просмотр изменений файла</sub></td>
</tr>
<tr>
<td><img src="docs/screenshots/palette.svg" alt="Command palette" width="320px"/></td>
<td><img src="docs/screenshots/models.svg" alt="Model selector" width="320px"/></td>
<td><img src="docs/screenshots/diff.svg" alt="Diff viewer" width="320px"/></td>
</tr>
</table>

<sub>Снимки собираются из настоящего интерфейса командой <code>python scripts/gen_screenshots.py</code> на демо-проекте.</sub>

</div>

### Бит — маскот rbit

Бит живёт в терминале (рисуется полублоками) и показывает, что делает агент: на старте машет рукой, пока модель думает — смотрит вверх с пузырём «…», во время инструментов работает с мини-терминалом, после ответа радуется или огорчается (`error`), при вопросе или подтверждении — удивляется, а если вы долго молчите, засыпает. Всего 12 эмоций. Выключить: `/mascot off` (или `"mascot": false` в конфиге).

<div align="center">
<img src="docs/screenshots/mascot.png" alt="Бит: 12 эмоций" width="720px"/>
</div>

## Возможности

| | |
|---|---|
| **Полноэкранный TUI** | Тёмный интерфейс на [Textual](https://textual.textualize.io/): Home View, сессии, inline-карточки инструментов с **цветными diff'ами** (зелёные/красные подложки, номера строк) и плоский сайдбар (Context · MCP · LSP · Todo · Files) |
| **Два агента (Tab)** | **Build** — свободно редактирует файлы и запускает команды, **Plan** — только читает, анализирует и составляет план, ничего не меняя |
| **Bang Shell (`!`)** | `!git status`, `!pytest` — команда выполняется мгновенно и **без траты LLM-токенов** |
| **Чекпоинты без Git** | `/checkpoint [имя]` — снимок всего проекта в `.rbit/checkpoints/`, `/rewind` — машина времени в любой момент, даже вне репозитория |
| **Память проекта** | `RBIT.md` + `/remember <правило>` — знания автоматически попадают в системный промпт каждой сессии |
| **Real-time Streaming** | Настоящий SSE-стриминг ответов OpenAI-совместимого API в реальном времени, с повторами на 429/5xx и экспоненциальным backoff |
| **Модели** | OpenRouter / OpenAI / DeepSeek / любой OpenAI-compatible endpoint + автообнаружение локальной **Ollama** (`F2`); кастомные заголовки (`extra_headers`); при 401/404 автоматический fallback на `rbit/smart-local` |
| **Инструменты** | Файлы: `read`, `write`, `edit` (fuzzy), `multi_edit`, `apply_patch` (**атомарно для нескольких файлов**), `notebook`. Поиск: `glob`, `grep`, `search` (BM25 по смыслу), `repo_map` (файлы по важности), `symbols`, `read_many_files`. Запуск: `bash` (фоновые задачи с логами — инструмент `job`), `terminal`, `run_tests` (**разбор pytest/jest/go/cargo в список падений**), `profile` (cProfile). Код: `codemod` (переименование по токенам → diff), `diagnostics`, `lint`, `lsp`. Данные: `sql` (SQLite, только чтение), `diagram` (Mermaid из реальных импортов), `git` (status/diff/log/blame/**conflicts**/branches/stash_list/reflog + bisect), `webfetch`, `websearch`. Агент: `plan`, `question`, `todowrite`, `subagent`, `schedule`. Полный справочник — [docs/site/tools.md](docs/site/tools.md) |
| **Планы — файлами** | В режиме Plan агент **не вставляет план в чат**, а сохраняет Markdown в `.rbit/plans/` (шаги чек-листом `- [ ]`), в чате остаётся путь и 2–4 строки. `/plans` — список и просмотр, `/execute` выполняет самый свежий план |
| **Вопросы агента** | Аккуратная карточка: вопрос, варианты с быстрым выбором цифрой, своя формулировка по набору текста; в чате — одна строка с ответом |
| **Маскот Бит** | Пиксельный помощник в терминале: 12 эмоций следуют за состоянием агента (думает, работает, готово, ошибка, спит), `/mascot on\|off` |
| **Порядок как в жизни** | Текст модели, карточки инструментов и итоговый ответ идут **в том порядке, в котором это происходило** (ничего не «прыгает» наверх) |
| **Провайдеры** | OpenAI-compatible (OpenRouter, OpenAI, DeepSeek, Ollama…), **нативные Anthropic и Gemini**: prompt-кэш, параллельные вызовы (`parallel_tool_calls`), расширенное мышление (`thinking_budget`), fallback на следующую модель, бюджеты `daily_budget_usd` / `max_cost_usd` |
| **Надёжность** | Защита от зацикливания по результату вызова, подсказка «нет правок 30 шагов», `turn_timeout_s`, авто-починка кривого JSON аргументов (оборванный не достраивается), чекпоинты, запись файлов атомарная |
| **Безопасность** | Песочница процессов (bwrap/Landlock/AppContainer/sandbox-exec), Secret Guard на чтение и запись, **подтверждение после веб/MCP-контента** (`untrusted_content_policy`), trust-store проектов, **аудит-лог с цепочкой хешей** (`rbit audit verify`), защита `rbit serve` от перебора токенов, `bandit` и `pip-audit` в CI — см. [SECURITY.md](SECURITY.md) |
| **Виртуальные аттачи** | `@diff`, `@staged`, `@git`, `@tree` — git-diff, staged-изменения, состояние ветки и дерево проекта попадают в контекст без чтения файлов |
| **Команды проекта** | Свои слэш-команды из `.rbit/commands/*.md` с подстановкой `{args}` и автодополнением в палитре |
| **Всё локально** | Сессии, конфиг, память и чекпоинты — в скрытой папке `.rbit/` вашего проекта. Точный подсчёт токенов при установленном `tiktoken` (`pip install -e ".[tokens]"`). Атомарная запись файлов, ротация чекпоинтов (20), лимит чтения 512 KB |
| **Защита от катастроф** | Deny-паттерны для `rm -rf /`, `mkfs`, `diskpart`, `git push --force`, fork bomb и т.п. блокируются до подтверждения |

## Установка

```bash
git clone https://github.com/DreyzeDev/rbit.git
cd rbit
pip install -e .        # ставит команду `rbit` в PATH
```

После установки достаточно набрать `rbit` в любом терминале, из любого каталога.
Для изолированной установки без глобальных зависимостей: `pipx install .`.

Если не хочется ставить в PATH, остаются варианты:

```bash
python -m rbit                          # из исходников
.\rbit.bat                              # Windows-лаунчер (использует .venv)
```

Запуск:

```bash
rbit                                  # TUI по умолчанию
rbit C:\path\to\project               # открыть конкретный воркспейс
```

## Как пользоваться

Единственный ввод — строка приглашения в нижней части экрана:

```
создай файл calc.py с калькулятором     ← обычный промпт агенту
/review src/app.py                      ← анализ файла
!pytest -q                              ← мгновенный шелл без токенов
@src/main.py найди утечку памяти        ← аттач файла к промпту
@diff почему тест падает                ← git-diff прямо в контекст
@tree + @git где точка входа            ← дерево проекта и состояние ветки
```

Свои команды: положите Markdown-файл в `.rbit/commands/`, например
`.rbit/commands/review.md` — и вызывайте его как `/review <аргументы>`
(`{args}` в шаблоне подставится автоматически).

Поддержка провайдеров через `/connect` (Base URL + API key):
`https://openrouter.ai/api/v1` · `https://api.openai.com/v1` · `http://localhost:11434/v1` · любой OpenAI-подобный.
Без ключа работает встроенный локальный Smart-агент `rbit/smart-local`.

## Горячие клавиши

<div align="center">

| Клавиша | Действие |
|---|---|
| `Tab` | Build ↔ Plan |
| `Ctrl+P` | Палитра команд |
| `F2` / `Ctrl+M` | Выбор модели |
| `Ctrl+T` | Темы (live preview) |
| `Ctrl+O` | Менеджер Todo |
| `Ctrl+B` | Показать/скрыть сайдбар (`F8` / `F9` — уже / шире) |
| `Ctrl+N` | Новая сессия |
| `Ctrl+Y` | Скопировать последний ответ |
| `Ctrl+F` | Поиск по сессии (сообщения и вывод инструментов) |
| `F3` / `Ctrl+H` | История промптов |
| `Ctrl+R` | Повторить последний промпт |
| `F6` | Остановить фоновые shell-процессы |
| `F7` | Свернуть все карточки инструментов |
| `Ctrl+L` | Очистить сообщения |
| `F1` | Шпаргалка по клавишам и командам |
| `!` + строка | Мгновенный шелл (без токенов) |
| `Esc` | Прервать агента (частичный ответ сохраняется как `interrupted`) |
| `Ctrl+Q` | Выход |

</div>

## Слэш-команды

```
/plan <задача>        Исследовать и сохранить план файлом   /plans [N]   Список планов / открыть N-й
/execute              Выполнить последний план в Build      /bug <симптом> Воспроизвести, bisect, исправить
/checkpoint [имя]     Снимок проекта (без Git)              /rewind       Откат к снимку
/remember <правило>   Память проекта                        /export       Экспорт сессии в Markdown
/todo [задача]        Чеклист                               /undo · /redo Отмена / возврат правок файлов
/models · /themes     Модель и тема                         /effort       Reasoning effort (auto/low/medium/high)
/permissions          Что можно без вопросов                /connect      Провайдер (URL + ключ)
/sessions · /new      Сессии                                /fork [N]     Ветка сессии от сообщения N
/compact              Сжать контекст                        /retry        Повторить последний промпт
/commit               Черновик коммита по diff              /diff         Сводка изменений
/search <запрос>      Поиск по сессии                       /copy         Скопировать последний ответ
/init                 Анализ проекта + план                 /doctor       Диагностика (API, Git, Ollama...)
/clear · /help · /exit
```

## CLI (headless / CI)

```bash
rbit run "исправь flake8-предупреждения"      # выполнить задачу без TUI
rbit run --stdin "ревью этого diff" < diff.txt
rbit run --json "..."                         # структурированный JSON-вывод для CI
rbit run --output-format jsonl "..."          # событийный поток tool_call/message/done
rbit commit [dir]                             # черновик сообщения коммита (--apply)
rbit update [--check] [--json]                # проверка/установка новой версии с PyPI
rbit --generate-completion bash|zsh|powershell  # скрипт автодополнения
rbit --profile work run "..."                 # оверлей настроек из config.json
rbit --effort high run "..."                  # reasoning effort для reasoning-моделей
rbit --allow-outside run "..."                # разрешить доступ к путям вне workspace
rbit doctor                                   # диагностика окружения и конфига (в т.ч. ключи открытым текстом)
rbit audit [summary|tail|verify]              # журнал действий агента; verify проверяет цепочку хешей
rbit stats                                    # аналитика токенов и расходов
rbit sessions                                 # список сохранённых сессий
rbit init                                      # создать RBIT.md и .rbit/memory.md
rbit sessions --prune 30d                      # удалить сессии/чекпоинты старше 30 дней
rbit export -o report.md                      # выгрузить переписку в Markdown
rbit map                                      # карта проекта: файлы, языки, бюджет токенов
rbit map --json --max-tokens 4000             # структурированный вывод для CI
rbit lint                                     # ruff (или встроенные диагностики); exit 1 при ошибках
rbit lint --json                              # JSON-отчёт для CI
```

## iPhone-приложение (нативное)

В `ios/` лежит **нативный SwiftUI-клиент rbit** (iOS 17+), не PWA. Он
подключается к вашему ПК через новый LAN-сервер rbit CLI:

```bash
rbit mobile -d C:\path\to\project
```

Команда поднимает `http://<LAN-IP>:8333`, печатает токен, ссылку
`rbit://connect?...` и QR-код (если установлен `pip install "rbit[mobile]"`).
По умолчанию `rbit mobile` включает подтверждение bash-команд из iPhone;
отключить: `--no-approvals`.

В приложении:

- нижний liquid-glass таб-бар: **Новый / История / Настройки**;
- аватар и профиль, темы **rbit Dark / rbit Light**;
- выбор модели, effort (`auto/low/medium/high`) и агента (`Build/Plan`);
- потоковый ответ, reasoning, tool-карточки с diff и выводом;
- история сессий `.rbit/sessions`, продолжение по нажатию, поиск и переименование;
- разрешения на опасные команды и стоп текущего хода.

Подробная инструкция: [`ios/README.md`](ios/README.md). Xcode-проект можно
открыть на Mac; для Windows в репозитории есть GitHub Actions workflow, который
собирает неподписанный IPA для Sideloadly/AltStore.

## Тесты

```bash
.venv\Scripts\pytest -v
```

Headless-тесты прогоняют настоящий TUI через Textual Pilot: Home→Session переходы,
Todo-лист, diff-карточки, undo/redo, чекпоинты, память проекта, модалки и CLI-подкоманды.

## Структура проекта

```
rbit/
├── app.py · widgets.py · modals.py   # Textual TUI: экраны, карточки, диалоги
├── cli.py                            # CLI: run · serve · doctor · audit · stats · sessions · export · map · lint …
├── agent.py                          # Движок: три протокола (OpenAI-compat / Anthropic / Gemini), стриминг, защита от зацикливания
├── tools.py                          # Инструменты, права, песочница, чекпоинты, undo/redo
├── testparse.py · search_index.py    # run_tests (разбор раннеров) и BM25-поиск
├── repomap.py · diagram.py           # Карта репозитория и Mermaid-графы импортов
├── codemod.py · profiling.py         # Переименование по токенам, отчёт cProfile
├── toolargs.py · errors.py           # Разбор аргументов вызовов, классификация ошибок провайдеров
├── audit.py · throttle.py            # Аудит-лог с цепочкой хешей, защита сервера от перебора
├── storage.py · models.py · usage.py # Сессии, конфиг, структуры данных, учёт и бюджеты
├── sandbox/ · trust.py · envscrub.py # Песочница процессов, trust-store, чистка окружения
├── lsp.py · mcp.py · skills.py       # LSP, MCP-серверы, навыки и субагенты
└── themes.py · configcheck.py        # Темы, проверка конфига
desktop/ · ios/                       # Десктоп-клиент и нативный iOS-клиент
scripts/                              # gen_screenshots.py · gen_tool_docs.py · check_versions.py …
docs/                                 # Сайт, справочники, PLAN-100.md (план развития)
```

## Дорожная карта

Публичный roadmap (P0–P3, статусы `Completed` / `In Progress` / `Planned` и результаты проверок) — в [docs/ROADMAP.md](docs/ROADMAP.md).
Актуальный внутренний бэклог — в [docs/IMPROVEMENTS.md](docs/IMPROVEMENTS.md) и [docs/IMPROVEMENTS-2.md](docs/IMPROVEMENTS-2.md).

- [x] Real-time SSE-стриминг
- [x] Чекпоинты без Git + `/rewind`
- [x] Проектная память (`RBIT.md`, `/remember`)
- [x] Параллельные read-only инструменты и авто-диагностика
- [x] Секрет-гард и авто-чекпоинты перед правками
- [x] Виртуальные аттачи `@diff`/`@git`/`@staged`/`@tree` и команды проекта
- [x] Суб-агент `subagent(explore)`
- [x] Умная компакция контекста, `/retry` и `/fork`
- [x] `rbit map` и инструмент `lint` (ruff с fallback на AST)
- [x] Точный подсчёт токенов (`tiktoken`), retry/backoff на 429/5xx, `/commit`
- [x] CI: GitHub Actions — `pytest` + `ruff` на каждый push
- [x] `.gitignore` для `glob`/`grep`, fuzzy-`edit`, контекстный `grep`, `rbit lint`
- [x] Deny-паттерны для катастрофических shell-команд
- [x] `symbols`, read-only `git`, `/copy`, `rbit init`, `sessions --prune`
- [x] Fallback на smart-local, `run --stdin`, атомарная запись, лимиты чтения и чекпоинтов, ANSI-санитайз
- [x] Компактный режим (<100 колонок), тема high contrast, `rbit commit`, JSONL-поток, shell completion
- [x] Индикатор Ollama в сайдбаре, экран помощи `F1`, флаги `--quiet/--verbose/--trace`, pre-commit
- [x] `bash` timeout/background, читаемый `webfetch`, ripgrep-grep, профили `--profile`, изолированный conftest
- [x] Кэш списка файлов, keep-alive пул `httpx`, проверка ключа в `/connect`, недавние в палитре, community-доки
- [x] Импорт всех моделей провайдера в отдельную категорию при `/connect`
- [x] Автопоиск моделей: кэш в конфиге, фоновое обновление при старте, `/connect` и открытии селектора
- [x] Выбор reasoning effort (`/effort`, `--effort`) для o-серии, DeepSeek R и thinking-моделей
- [x] `apply_patch` (unified diff), кнопка stop для фоновых `bash`, поиск по сессии (`Ctrl+F`)
- [x] `rbit update` (PyPI), единый источник правды для Todo (todowrite ↔ сайдбар)
- [x] Сохранение частичного ответа при `Esc`, `Enter`/`F7` для карточек, «прилипающая» прокрутка
- [x] Дебаунс записи сессии, запрет путей вне workspace (`--allow-outside`)
- [x] Бюджет хода (`max_steps`, `max_cost_usd`), восстановление после краха, ленивый рендер истории
- [x] Копирование пути/команды правым кликом, retry (`Ctrl+R`) с подсказками при ошибках API
- [x] Нативные Anthropic и Gemini, prompt-кэш, расширенное мышление, `parallel_tool_calls`, failover моделей
- [x] Атомарный многофайловый `apply_patch`, `run_tests`, `search`, `repo_map`, `codemod`, `sql`, `diagram`, `profile`, `job`
- [x] Планы файлами (`plan`, `/plans`, `/execute`), аккуратные вопросы и диалоги подтверждения
- [x] Подтверждение после недоверенного контента, аудит-лог с цепочкой хешей, защита `rbit serve` от перебора токенов
- [x] `bandit`, `pip-audit` и SBOM в CI, сайт на GitHub Pages
- [ ] Дальше — [docs/PLAN-100.md](docs/PLAN-100.md): план из 100 пунктов (надёжность, безопасность, инструменты, TUI, десктоп, процессы)

## Лицензия

[MIT](LICENSE) © [DreyzeDev](https://github.com/DreyzeDev)

---

<div align="center">
<sub>Сделано на <a href="https://textual.textualize.io/">Textual</a> · <a href="https://github.com/DreyzeDev/rbit">поставь звезду, если пригодилось</a></sub>
</div>
