# Сопровождение профилей Hermes в Docker

Команды `hermes` выполняйте во встроенном **Terminal** [Webapp](http://127.0.0.1:9120/), команды Docker — на Mac из `/Users/alfa/IdeaProjects/AI/hermes-template`. В контейнере `uname -s` показывает `Linux`, а `default` живёт в `/opt/data`.

## Установка профиля через Terminal Webapp

Откройте чат и нажмите **Terminal**. Проверьте список профилей и манифест нужной роли. Для `debugger` укажите `role=debugger`, когда есть `profiles/debugger/distribution.yaml`.

```sh
repo=/Users/alfa/IdeaProjects/AI/hermes-dev-profiles
role=profile-maintainer
hermes profile list
cat "$repo/profiles/$role/distribution.yaml"
```

Если профиль ещё не установлен, выполните в той же вкладке:

```sh
hermes profile install "$repo/profiles/$role" --yes &&
hermes profile info "$role"
```

Сверьте `Version` и `Source`, затем выберите профиль в новом чате. Если его ещё нет в списке Webapp, обновите вкладку. Если изменили подключения каталогов в `compose.override.yaml`, на Mac выполните `docker compose up -d --wait hermes`. [Команда установки](https://hermes-agent.nousresearch.com/docs/reference/profile-commands#hermes-profile-install)

## Обновление профиля

Сначала внесите и проверьте изменения в Git по [общей процедуре сопровождения](profiles/profile-maintainer/skills/maintain-profile-packages/SKILL.md). Сверьте `Source` в рабочем Hermes и доставьте туда проверенную ревизию.

```sh
hermes profile info analyst
```

У `analyst` старый путь в томе связан с текущим каталогом роли через `compose.override.yaml`. Если у другого профиля `Source` указывает на снимок, обновите этот снимок перед запуском команды.

```sh
hermes profile update analyst --yes &&
hermes profile info analyst &&
hermes -p analyst skills list --enabled-only
```

Обычное обновление сохраняет локальный `config.yaml`. Новые ключи применяйте адресно. `--force-config` заменяет файл целиком. Изменения навыков и `SOUL.md` проверяйте в новом чате. [Команда обновления](https://hermes-agent.nousresearch.com/docs/reference/profile-commands#hermes-profile-update)

## Поручение для `profile-maintainer`

Укажите репозиторий, профиль, нужные правки и где их применить. Например:

> Добавь примеры в `acceptance-criteria` профиля `analyst` в `/Users/alfa/IdeaProjects/AI/hermes-dev-profiles`. Подними версию и проверь изменение в Git. Примени согласованную ревизию в рабочем Hermes и верни дифф, SHA и установленную версию.

При `Input required` проверьте запрос в интерактивном чате. Запись за пределами `HERMES_WRITE_SAFE_ROOT` и в защищённый `SOUL.md` проходит отдельную проверку. Compose управляется с Mac. [Правила профиля](profiles/profile-maintainer/SOUL.md#применение-изменений-в-hermes)

## MCP, плагины и Workflows

**MCP.** В v0.23.5 сервер подключается через `mcp_servers` в установленном `config.yaml`. Файл `mcp.json` доставляется как артефакт поставки. Укажите путь внутри контейнера или используйте `mcp add example --url <URL>` для HTTP.

```sh
hermes -p analyst mcp add example --command python3 --args /absolute/path/server.py
hermes -p analyst mcp test example

# При изменении пути к серверу
hermes -p analyst config set mcp_servers.example.args '["/absolute/path/server-v2.py"]'
hermes -p analyst mcp test example
```

**Плагин.** Задайте проверенный источник `PLUGIN_GIT_URL`, полный SHA `PLUGIN_COMMIT` и имя `PLUGIN_NAME`.

```sh
hermes -p analyst plugins install "$PLUGIN_GIT_URL" --ref "$PLUGIN_COMMIT" --no-enable
hermes -p analyst plugins enable "$PLUGIN_NAME"
hermes -p analyst plugins doctor "$PLUGIN_NAME" --ci
```

Для обновления того же источника укажите новый SHA и флаги `--force --enable`. Для MCP и плагинов проверьте доступность инструмента в новом чате целевого профиля. [MCP](https://hermes-agent.nousresearch.com/docs/user-guide/features/mcp) · [Плагины](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins)

**Workflows.** Графы и `workflow_team.json` доставляются через `profile update`. При первом включении `hermes-workflows` добавьте его в `plugins.enabled` целевого профиля и выполните `docker compose restart hermes` на Mac. [Установщик Compose](../hermes-template/config/workflows/install.sh)

**Проверено.** В пробном `HERMES_HOME` агент установил профиль, добавил навык и обновил поставку с сохранением модели. Также проверены добавление и обновление локального MCP и плагина по SHA, валидация графа и установка общих навыков в `default`. Запись через инструмент агента вне разрешённого корня потребовала подтверждения.

## Общие навыки в `default`

Для обычных рабочих поручений откройте [чат `orchestrator` со штатным Kanban](README.md#постановка-задачи-из-чата).

Скопируйте весь каталог навыка, включая скрипты и справки. Ниже `repo` — переменная из первого блока.

```sh
skill=route-workflows
target="/opt/data/skills/$skill"
mkdir -p "$target"
cp -R "$repo/shared/$skill/." "$target/"
hermes -p default skills list --enabled-only | grep "$skill"
```

В прежней схеме маршрутизации из чата `default` выбор workflow выполняет `route-profile-tasks` с правилом в `SOUL.md`.

```sh
/opt/hermes/.venv/bin/python "$repo/scripts/install-default-routing.py" --home /opt/data
hermes -p default skills list --enabled-only | grep route-profile-tasks
```

Откройте новый чат `default`. Явный вызов навыка — `/имя-навыка`. [Единая точка входа](README.md#единый-вход-через-default)
