# Профили Hermes для разработки

В `profiles/` находятся восемь базовых дистрибутивов для Hermes Agent
v0.23.7 и новее и отдельная поставка `devops` для наблюдения CI.
Точка входа — `orchestrator`. Профили выполняют работу на штатной доске
Kanban. Поле `distribution_owned` перечисляет файлы, которые Hermes
устанавливает из каталога роли.

## Постановка задачи из чата

Установите `orchestrator` из проверенного checkout и выберите активным профилем.
Поставка включает штатный набор инструментов `kanban` для CLI, ACP и Desktop.

```sh
hermes profile install ./profiles/orchestrator
hermes profile use orchestrator
hermes chat
```

В поручении укажите ожидаемый результат и, если нужны исходники, абсолютный
Git-корень рабочей копии. `orchestrator` выбирает исполнителя по результату
поручения. Требования получает `analyst`, архитектуру — `architect`, правки
кода или диагностику с терминалом — `developer`. План, несколько этапов или
итог выполнения получает `planner`. Отдельное ревью получает `reviewer`,
проверку версии — `tester`, сопровождение Hermes — `profile-maintainer`.
Если известны только имя репозитория или общий каталог, профиль уточнит
точный путь до постановки.
[Правила роли](profiles/orchestrator/SOUL.md)

> Поставь задачу `developer` в `ita-api`. Рабочая копия — `<абсолютный путь к ita-api>`.
> Добавь GET-эндпоинт для получения пакета услуг клиента по PIN.
> Сначала проверь существующий контракт получения ПУ.

В том же чате можно спросить «Как там задача про получение ПУ по PIN?». Для выполнения
карточек нужен запущенный gateway и настроенная модель профиля-исполнителя.
[Штатный Kanban Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban)

Для отдельной сверки попросите «Собери итог выполнения по карточкам разработки
и QA». `orchestrator` передаст связанные карточки `planner`, который проверит
статус обязательных карточек, версию кандидата и вердикты ревью и теста.

Для самостоятельного ревью укажите объект проверки и скажите, что нужен
только отчёт. Для отдельного теста укажите версию, среду, сценарий и ожидаемый
результат. Для QA реализации сошлитесь на карточку разработки или назовите
её в чате, где она уже известна. `orchestrator` связывает её через `parents`
и передаёт `tester` режим «QA после ревью». Для сопровождения Hermes укажите
Git-источник или целевой профиль и требуется ли обновлять установленную
поставку.

## Установка профилей

Выполните из проверенного checkout поставки. Для базового цикла установите
`planner`, `developer`, `reviewer` и `tester`. Для соответствующих поручений
установите также `analyst`, `architect` и `profile-maintainer`.

```sh
for role in planner developer reviewer tester; do
  hermes profile install "./profiles/$role"
done
```

Настройте модель для каждого исполнителя через `hermes -p <роль> model`.
Для чистой установки восстановите штатный навык ревью, если диспетчер
не находит `sdlc-review`.

```sh
hermes -p reviewer skills reset sdlc-review --restore --yes
```

### Когда подключать дополнения

Штатного Kanban достаточно для обычной разработки, ревью и тестирования.
Выбирайте дополнение по задаче. [Инструкции подключения](#подключаемые-возможности)

- Проверка точного снимка нужна, когда требуется сверять объявленные входы кандидата между ревью и QA.
- Подключайте формальный маршрут Workflows, когда нужен отдельный граф с согласованием владельца, наблюдение CI по точной ревизии или сборка частей с проверкой общего кандидата.
- Индекс кода подключайте к `developer` или `architect` для навигации по связям в выбранном checkout.
- Миграция Source применяется при переключении рабочего Work с сохранением карточек и запусков. Отдельная роль обновляется по инструкции ниже.

Для визуальной концепции, макета или браузерного прототипа установите
`design-director` в тот же Hermes Home по руководству отдельной поставки
[Hermes AI Design Studio](https://github.com/ai-monkey-base/hermes-designer-profiles#поставка-p3-из-git).
До задания сверьте его `Source` и наличие `frontend-design`.

## Обновление профиля

Сначала зафиксируйте Git-ревизию и [проверьте её исходники](#проверка-исходников-поставки).
В рабочем Hermes запишите версию и `Source` установленной роли. Доставьте
проверенную поставку по этому пути или URL и сверьте её с проверенным коммитом.
Штатное обновление читает содержимое записанного `Source`.

```sh
hermes profile info reviewer
hermes profile update reviewer
hermes profile info reviewer
hermes -p reviewer skills list --enabled-only
```

После обновления сверьте `Source` и версию с ожидаемыми, а управляемые файлы —
с проверенной Git-ревизией. Откройте новый чат роли для проверки изменённого
навыка или инструмента. Обычное обновление сохраняет настройки из локального
`config.yaml`. При переходе со старых поставок сверяйте настройки
с [процедурой миграции](docks/hermes-workflow-routing-design.md#переход-на-штатный-kanban).
[Руководство Hermes по обновлению](https://hermes-agent.nousresearch.com/docs/reference/profile-commands)

## Проектные навыки

В штатных профилях Hermes ищет навыки в `.hermes/skills` и `.agents/skills`
рабочей копии. Для загрузки проектных навыков дайте доверие нужной роли для
конкретного checkout, например командой
`hermes -p tester skills trust /абсолютный/путь/к/репозиторию`. Откройте свежий
сеанс роли в этом checkout. [Проектные навыки Hermes](https://github.com/NousResearch/hermes-agent/blob/v0.23.6/website/docs/user-guide/features/skills.md#project-local-skills)

При обновлении старого локального YAML включите `skills.project_discovery`,
если он отключён. У `orchestrator` включите набор `skills` на нужных
поверхностях, у `tester` добавьте его в `platform_toolsets.cli` и уберите
одноимённую запись из `agent.disabled_toolsets`. Сохраните
`skills.write_approval: true` и настроенные навыки обязательных карточек.

## Базовый цикл Kanban

Базовый цикл выполняется на одной штатной доске. Составную задачу ведёт
`planner` с навыком `plan-delivery`. Он ставит реализацию, когда она входит
в поручение. [Планирование](profiles/planner/skills/plan-delivery/SKILL.md)

1. Укажите рабочую копию, результат и критерии в поручении. Части в одной
   копии по умолчанию идут в одной карточке разработки с общим ревью и QA.
   При отдельном промежуточном QA попросите продолжить следующую часть после
   его успешного результата. `planner` сверит предыдущего кандидата и
   свяжет QA с новой карточкой через `parents`.
2. Разработчик передаёт ту же карточку `reviewer` через `kanban_request_review`.
   Ревьюер одобряет штатным `kanban_complete` или возвращает замечание через
   `kanban_request_changes` с ID замечания в `reason`. Критерий закрытия хранится
   в комментарии карточки. Если спор по тому же ID повторился, ответьте в
   заблокированной карточке и разблокируйте её. Hermes продолжит прежнюю фазу.
3. После одобрения попросите `orchestrator` создать связанную карточку для
   `tester` с навыками `verify-candidate` и `run-verification`. Для локального
   теста берётся рабочая копия одобренной карточки разработки. Ревью хранит доказательство
   `qa_candidate` по проверенным файлам, а тестировщик сверяет его перед
   запуском. Если правки изменились после одобрения, сначала запросите
   повторное ревью. Для строгого контроля объявленных входов используйте
   [проверку точного снимка](docks/hermes-candidate-verification.md).
4. При дефекте создайте связанную карточку `planner` с воспроизведением.
   Пропущенный обязательный тест остаётся в заблокированной карточке QA с
   отметкой `not_run`, в том числе после успешной сборки.

[Цикл ролей](docks/hermes-dev-profiles-implementation-spec.md#4-workflow-на-одной-доске-hermes-kanban) ·
[Штатные переходы Hermes](https://hermes-agent.nousresearch.com/docs/user-guide/features/kanban)

## Проверка исходников поставки

Из checkout репозитория проверьте коммит с изменениями. Используйте Python
3.14 и `ruamel.yaml` 0.18.16, например через `uv`.

```sh
revision=$(git rev-parse HEAD)
uv run --no-project --python 3.14 --with 'ruamel.yaml==0.18.16' \
  python -B scripts/check-profile-sources "$revision"
```

Команда принимает SHA, ветку или тег. Она проверяет манифесты из
`profiles/`, их `distribution_owned` и требования к Hermes. Целевую версию
задаёт `HERMES_VERSION` в самом скрипте (сейчас `1.0.0`): поднимайте её
вместе с `hermes_requires` в манифестах. Затем сверяет копии общих навыков
командой выбранной ревизии и запускает
модульные тесты в том же Git-снимке. Правьте общие навыки в `shared/` и
обновляйте копии через `python -B scripts/sync-route-workflows.py --write`.
Идентичность копий `qa-evidence.py` проверяет [тест QA](tests/test_qa_evidence.py).
Исполнение ролей и переходы по карточкам проверяйте отдельно по
[матрице проверок](docks/hermes-dev-profiles-implementation-spec.md#8-проверки-поставки-и-рабочих-сценариев).

### Терминал на macOS

Роли с инструментом `terminal` получают общий навык
[`macos-terminal`](shared/macos-terminal/SKILL.md). Он описывает оболочку
инструмента (`/bin/bash` 3.2), границы времени, фоновые запуски и отличия
BSD-утилит macOS от GNU. Правьте источник в `shared/macos-terminal/` и
синхронизируйте копии тем же скриптом.

## Сопровождение дистрибутивов в Hermes

Пошаговое [руководство по сопровождению в Docker](hermes-profile-maintenance-guide.md)
охватывает обновление профилей, подключение MCP и плагинов и установку общих
навыков в `default`.

[`profile-maintainer`](profiles/profile-maintainer/distribution.yaml) ведёт
сопровождение репозиториев. Для изменения нескольких репозиториев
`planner` поставит по карточке на Git-корень. Правки к собственной
поставке `profile-maintainer` проходят независимое ревью на той же
карточке. Затем попросите применить одобренный SHA. `orchestrator`
назначит `profile-maintainer` связанную карточку для применения через
записанный `Source`.

В Docker установите `profile-maintainer` по [гайду](docks/hermes-docker-profile-install-guide.md)
и подключите `hermes-workflows` по шагу из того же гайда.
В настроенной сессии `profile-maintainer` доступны
`maintain-profile-packages`, `validate-profile-workflows` и
`evaluate-profile-skills`.

Для аудита с подключённым плагином Workflows перечислите доступные внутри
Hermes каталоги, профили, навыки или графы и ожидаемый результат.
`profile-maintainer` выберет
[`profile-maintenance-audit`](profiles/profile-maintainer/workflows/library/profile-maintenance-audit.json)
для подходящего запроса и передаст в граф ваши ограничения.

В этом репозитории есть и проектный навык для `developer`. Запускайте его
из отдельной ветки или worktree. Штатное доверие применяется к выбранному checkout.

```sh
hermes -p developer skills trust
hermes --cli -p developer chat --in "$(pwd -P)"
```

В чате запустите `/profile-maintenance` и укажите роль и нужное изменение.
Навык использует ту же процедуру Git-поставки, что и `profile-maintainer`.

<a id="подключаемые-возможности"></a>

## Workflows и подключаемые возможности

У каждой роли один источник поставки в `profiles/<роль>/`. Графы
хранятся в `workflows/library/` у профиля-владельца.

- `planner` — формальный план по согласованному checkout.
  [plan-change.json](profiles/planner/workflows/library/plan-change.json)
- `devops` — оценка статуса CI по зафиксированной ревизии. Профиль
  устанавливается для поручений на наблюдение CI.
  [observe-delivery.json](profiles/devops/workflows/library/observe-delivery.json)
- `profile-maintainer` — аудит поставок, навыков и графов.
  [profile-maintenance-audit.json](profiles/profile-maintainer/workflows/library/profile-maintenance-audit.json)

Для подключения используйте инструкции по [проверке точного снимка
кандидата](docks/hermes-candidate-verification.md), [планированию,
наблюдению CI и сборке общего кандидата](docks/hermes-delivery-workflows.md)
или [индексу кода](docks/hermes-code-index.md). Для смены Git-ревизии
Work с сохранёнными карточками и запусками используйте
[процедуру миграции](docks/hermes-source-migration.md).

### Архитектурный линтер `developer`

Навык `deslop-please` поставляется с профилем `developer`. В новом окружении
после установки или обновления профиля один раз подготовьте бинарник там,
где работает терминал профиля. Установщик использует
[релиз v0.2.0](https://github.com/deterministic-machines/deslop-please/releases/tag/v0.2.0).

```sh
DEVELOPER_CONFIG=$(hermes -p developer config path) &&
DESLOP="$(dirname "$DEVELOPER_CONFIG")/skills/deslop-please/scripts/deslop.py" &&
python3 "$DESLOP" install &&
python3 "$DESLOP" run --version
```

Установщик проверяет SHA-256 архива и размещает бинарник только в каталоге
профиля. Готовые бинарники есть для Linux x86_64/arm64 и macOS arm64.
В чате `developer` вызовите `/deslop-please` и укажите рабочую копию приложения.
Для запуска из терминала перейдите в корень рабочей копии и выполните
`python3 "$DESLOP" run --lang python`.
Запуск не обращается к сети. Проверка консультативная, если правила
приложения не требуют иного; CI профиля не меняется.

### MCP профиля `developer`

Свежая установка `developer` включает Sequential Thinking, Context7 и
Playwright. Для Playwright нужен Chrome в среде Hermes. Настройки JetBrains и
трёх PostgreSQL-серверов также поставляются и включаются в локальном профиле
после подготовки окружения.

Для `jetbrains` включите MCP Server в IntelliJ IDEA. Поставка использует
`~/Applications/IntelliJ IDEA.app` и порт `64342`. Для PostgreSQL запустите
Docker и поместите `.env_prodcat`, `.env_prodprofile_u` и `.env_designer`
в подкаталог `env` установленного профиля `developer`. Корень профиля
показывает `dirname "$(hermes -p developer config path)"`. Используйте права
`0700` для `env` и `0600` для файлов. Hermes передаёт Docker путь к env-файлу.

Включите нужные серверы и проверьте соединение. Например, для `postgres_prodcat`:

```sh
hermes -p developer config set mcp_servers.postgres_prodcat.enabled true
hermes -p developer mcp test postgres_prodcat
```

После обычного обновления Hermes сохраняет локальный `config.yaml`. В ранее
установленном профиле сохраняйте действующие настройки MCP и переносите из
поставки нужные записи `mcp_servers` и соответствующие `platform_toolsets.cli`.

### Корпоративные MCP в нативных профилях Hermes

В `planner` и `analyst` включён общий сервер `atlassian` для чтения Jira и
Confluence, включая дочерние страницы и комментарии. Команда `mcp-atlassian`
должна быть доступна в `PATH` процесса Hermes. Для Server/Data Center задайте
в `.env` каждого профиля `JIRA_URL`, `JIRA_PERSONAL_TOKEN`, `CONFLUENCE_URL`
и `CONFLUENCE_PERSONAL_TOKEN`.

Для Jira Cloud замените `JIRA_PERSONAL_TOKEN` в `mcp_servers.atlassian.env`
ссылками на `JIRA_USERNAME` и `JIRA_API_TOKEN`. Для Confluence Cloud
аналогично замените `CONFLUENCE_PERSONAL_TOKEN` ссылками на
`CONFLUENCE_USERNAME` и `CONFLUENCE_API_TOKEN`. Задайте в `.env` email
аккаунта и API-токен для соответствующего сервиса.
[Авторизация MCP Atlassian](https://mcp-atlassian.soomiles.com/docs/authentication)

В поставках `developer` и `devops` есть отключённый сервер `grafana`.
Установите `uvx` и задайте `GRAFANA_URL` и
`GRAFANA_SERVICE_ACCOUNT_TOKEN` в `.env` каждого профиля. Используйте
сервисный аккаунт с правами чтения нужных дашбордов и источников данных.
[Grafana MCP](https://github.com/grafana/mcp-grafana/tree/v2.7.0)

В `developer` и `devops` сервер `elasticsearch` запускает `kibana-mcp@0.1.1`
через `uvx`. В `.env` каждого профиля задайте `KIBANA_URL` с базовым адресом
Kibana, включая её путь на сервере, а также `KIBANA_USERNAME` и
`KIBANA_PASSWORD`. Для запросов к Elasticsearch MCP использует прокси Kibana
Console. Проверка TLS-сертификата включена.
[Документация kibana-mcp 0.1.1](https://pypi.org/project/kibana-mcp/0.1.1/)

В `developer` включён сервер `tarantool`. Он запускается через `npx` и
публикует операции `GET` из OpenAPI-спецификации HTTP API Tarantool.
В `.env` задайте `TARANTOOL_API_URL` с базовым адресом API,
`TARANTOOL_OPENAPI_SPEC` с URL или абсолютным путём к спецификации
и `TARANTOOL_BASIC_AUTH` со значением Base64 от `логин:пароль`.
Префикс `Basic` добавляет профиль.
[Руководство OpenAPI MCP Server](https://github.com/ivo-toby/mcp-openapi-server/wiki/User-guide)

Корень установленного профиля показывает
`dirname "$(hermes -p <роль> config path)"`. Сохраните права `0600` на
`.env`. При переносе настроек в существующий `config.yaml` добавьте сервер
и его набор инструментов в `platform_toolsets.cli`. В `planner` и `analyst`
замените прежние серверы `jira` и `confluence` на `atlassian`, а их наборы
инструментов — на `mcp-atlassian`. После настройки запустите проверки.

```sh
hermes -p planner mcp test atlassian
hermes -p analyst mcp test atlassian
hermes -p devops config set mcp_servers.grafana.enabled true
hermes -p devops mcp test grafana
hermes -p developer mcp test elasticsearch
hermes -p devops mcp test elasticsearch
hermes -p developer mcp test tarantool
```

В новой сессии проверьте чтение доступной задачи Jira и страницы Confluence,
а также поиск известного дашборда Grafana и короткую выборку логов стенда
через `elasticsearch`.

## Разработка в Codex CLI

Запустите `codex` из корня репозитория. При первом открытии подтвердите доверие
к проекту, чтобы Codex загрузил [проектную конфигурацию MCP](.codex/config.toml).

В `.agents/skills/` доступны `$research`, `$writing-for-agents` и
`$diagnosing-bugs`. Выбрать навык можно через `/skills`. Снимки навыков взяты
из [mattpocock/skills](https://github.com/mattpocock/skills/tree/fe3b143d813e0d9f0b22531e4e4c5f239745d643).
Лицензия хранится [рядом с навыками](.agents/skills/LICENSE-mattpocock).

`context7` ищет публичную документацию Hermes по ID
`/nousresearch/hermes-agent`, а `openaiDeveloperDocs` ищет документацию
Codex. Оба сервера подключаются без ключей. Список настроенных серверов
показывает `codex mcp list`, активные инструменты сессии видны через `/mcp`.

Для PR и CI используйте `gh` с вашей авторизацией в GitHub. Подробнее о
выборе средств и проверке профилей см. [исследование Codex CLI](docks/codex-cli-tooling-research.md).
