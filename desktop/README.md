# rbit desktop

Electron-обёртка над `rbit serve` — GUI-клиент терминального агента rbit
(аналог десктоп-клиентов opencode).

## Как это работает

Electron запускает локальный бэкенд `python -m rbit.cli serve` (HTTP + NDJSON
стриминг) на `127.0.0.1:8337` и открывает чат-окно: сессии, стриминг ответа,
thinking-индикатор, карточки tool-вызовов. Сессии сохраняются штатным
хранилищем rbit (`.rbit/sessions`).

Требования: Python 3.10+ и установленный rbit (`pip install -e ..` в корне
репозитория).

## Интерфейс

- Слева панель сессий: у каждой название и статус («работает», «ждёт тебя», «готово»). Ctrl/⌘+B прячет её.
- В сессии шаги агента свёрнуты в одну строку, которую можно раскрыть. Если агент менял файлы, появляется строка «Изменено N файлов», она открывает отдельный экран ревью с диффом (Ctrl/⌘+Shift+G).
- Разрешение на команду показывается карточкой над полем ввода: «Отклонить» и «Разрешить» (с галочкой «больше не спрашивать»). Esc отклоняет.
- Поле ввода: «+» (режим агента и папка проекта), чип модели с полосками усилия и меню модели и усилия (Ctrl/⌘+M), микрофон, отправка. Бит сидит сверху на поле ввода и показывает, что происходит.
- Настройки (Ctrl/⌘+,) в стиле Codex: Общие, Модели, Песочница, Клавиши, Внешний вид, Бит, Инструкции, Архив. Тёмная и светлая тема.

## Запуск в dev-режиме

```bash
cd desktop
npm install
npm start
```

Переменные окружения:
- `RBIT_DESKTOP_PORT` — порт бэкенда (по умолчанию 8337)
- `RBIT_DESKTOP_WORKSPACE` — воркспейс (по умолчанию домашняя папка)

## Сборка инсталляторов

```bash
cd desktop
npm install
npm run dist
```

Артефакты появятся в `rbit-dist/` (NSIS/portable для Windows, dmg для macOS,
AppImage для Linux). На CI сборка идёт через workflow
`.github/workflows/desktop.yml` при пуше тега `v*`.

> Примечание: если `npm start` не находит бинарник Electron (пустой
> `node_modules/electron/dist`) — корпоративная политика `allow-scripts`
> заблокировала postinstall. Выполните `npm approve-scripts electron` и
> `node node_modules/electron/install.js`, либо собирайте через CI
> (`.github/workflows/desktop.yml` соберёт инсталляторы для Windows/macOS/Linux
> при пуше тега `v*`).

## Safety

The backend is started with `RBIT_APPROVALS=1`: every shell command the agent wants to run
opens an approval dialog (Allow once / Always allow this exact command / Deny, Esc denies).
The OS sandbox is on by default in the desktop app (`shell_sandbox: "auto"`: commands run inside
it when this machine has a sandbox backend, and the "Sandbox" chip shows `auto` or `off` when it
does not). Inside it there is no network and only the workspace is writable; to allow the network
set `"shell_sandbox_network": true` in `.rbit/config.json`, or turn the sandbox off with
`"shell_sandbox": "off"` there (or `RBIT_SHELL_SANDBOX=off` in the environment).
