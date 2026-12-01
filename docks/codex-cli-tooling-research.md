# Codex CLI для разработки Hermes Dev Profiles

Проверено 1 декабря 2026 года. На этом Mac установлены `codex-cli 0.172.0`, `gh 2.93.0` и `yq 4.53.2`. Codex CLI показывает `mattpocock-skills@mattpocock` версии `1.3.2` как установленный и включённый. Репозиторий содержит семь каркасов Hermes из YAML и Markdown, рабочую спецификацию и исследование в `docks/`. На момент исследования `git remote` вернул пустой результат. К моменту подключения инструментов `origin` указывает на GitHub. [Спецификация первой версии](hermes-dev-profiles-implementation-spec.md)

## Настройка в репозитории

`.agents/skills/` содержит `research`, `writing-for-agents` и `diagnosing-bugs` из ревизии `fe3b143d813e0d9f0b22531e4e4c5f239745d643` со всеми файлами этих навыков. Для работы в этом checkout выберите проектный экземпляр через `/skills`. [Первоисточник](https://github.com/mattpocock/skills/tree/fe3b143d813e0d9f0b22531e4e4c5f239745d643) · [Лицензия](../.agents/skills/LICENSE-mattpocock)

`.codex/config.toml` подключает `openaiDeveloperDocs` и `context7`. Оба публичных сервера ответили на запрос списка инструментов без ключей. Codex читает проектную конфигурацию после подтверждения доверия к checkout. [Конфигурация проекта](../.codex/config.toml) · [Область настроек Codex](https://learn.chatgpt.com/docs/config-file/config-basic)

## Что использовать сейчас

| Задача | Инструмент | Когда применять |
| --- | --- | --- |
| Вести работу по принятым правилам | Корневой `AGENTS.md` и штатный Codex CLI | При каждой работе с профилями. Codex читает инструкции при старте сессии. [Инструкции проекта](../AGENTS.md) · [Документация AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md) |
| Разобраться в поведении Hermes | Документация Nous Research, исходники нужного тега и установленный `research` | При изменениях `distribution.yaml`, `config.yaml`, Kanban и доставки навыков. Для навигации по официальной документации есть индекс `llms.txt` и справочный навык производителя. [Индекс Hermes](https://hermes-agent.nousresearch.com/docs/llms.txt) · [Навык Hermes v0.23.5](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/skills/autonomous-ai-agents/hermes-agent/SKILL.md) |
| Писать инструкции и навыки | Установленный `writing-for-agents` | При правках `AGENTS.md`, `SOUL.md` и `SKILL.md`. Условия запуска, входы и результат берите из спецификации роли. [Исходник навыка](https://github.com/mattpocock/skills/blob/fe3b143d813e0d9f0b22531e4e4c5f239745d643/skills/productivity/writing-for-agents/SKILL.md) |
| Проверить локальный дифф | `git status`, `git diff`, `/review` или `codex review --uncommitted` | При ревью незакоммиченных изменений. В запросе укажите нужный раздел спецификации или новые файлы. [Команды Codex CLI](https://learn.chatgpt.com/docs/cli/reference#codex-review) |
| Проверить состав поставки | `rg`, установленный Mike Farah `yq` и штатные команды Hermes | Для YAML и путей используйте локальное чтение. При изменении доставки пройдите установку и обновление пробного профиля. [yq](https://github.com/mikefarah/yq) · [Дистрибутивы Hermes v0.23.5](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profile-distributions.md) |

Для первого этапа реализации достаточно этого набора и двух подключённых источников публичной документации. За GitHub, CI и карты кода беритесь по мере появления соответствующих задач.

## Скиллы и плагины Codex

| Навык или пакет | Применение в проекте | Источник |
| --- | --- | --- |
| `mattpocock-skills:research` | Проверить контракт по первоисточникам и сохранить находки в `docks/`. Подходит для новой возможности Hermes, смены версии или выбора инструмента. | [Исходник](https://github.com/mattpocock/skills/blob/fe3b143d813e0d9f0b22531e4e4c5f239745d643/skills/engineering/research/SKILL.md) |
| `mattpocock-skills:writing-for-agents` | Поддерживать короткие инструкции в `AGENTS.md` и точные условия запуска в `SKILL.md`. | [Исходник](https://github.com/mattpocock/skills/blob/fe3b143d813e0d9f0b22531e4e4c5f239745d643/skills/productivity/writing-for-agents/SKILL.md) |
| `mattpocock-skills:diagnosing-bugs` | Разобрать воспроизводимый сбой установки, обновления, загрузки навыка или маршрута Kanban. Зафиксировать симптом, проверить гипотезу, повторить сценарий. | [Исходник](https://github.com/mattpocock/skills/blob/fe3b143d813e0d9f0b22531e4e4c5f239745d643/skills/engineering/diagnosing-bugs/SKILL.md) |
| `mattpocock-skills:code-review` | Проверяет изменения ветки по правилам и спецификации в двух проходах. Навык строит дифф `<base>...HEAD` и использует контекст исходной задачи. Для свежего локального диффа подходит штатный `/review`. | [Исходник](https://github.com/mattpocock/skills/blob/main/skills/engineering/code-review/SKILL.md) |
| `grilling`, `codebase-design`, `tdd`, `pr` из того же пакета | Помогают разобрать спорное решение процесса, спроектировать границы модуля, изменить исполняемую логику и подготовить описание PR соответственно. | [Каталог Matt Pocock](https://github.com/mattpocock/skills) |
| Системные `openai-docs`, `skill-creator`, `skill-installer` | Документация Codex, создание навыка для самого Codex, подключение выбранного внешнего навыка. При написании навыка Hermes ориентируйтесь на спецификацию роли и контракт Hermes. | [Системные навыки Codex](https://learn.chatgpt.com/docs/build-skills#where-to-save-skills) · [OpenAI Docs в Codex](https://developers.openai.com/learn/developers-codex-plugin) · [Каталог OpenAI](https://github.com/openai/skills) |
| `Superpowers` | Готовый процесс проектирования, планирования, TDD и ревью для задач с несколькими модулями. Уместен при работе с исходниками приложения. Текущие роли Hermes можно собирать по уже согласованной спецификации. | [Процесс и установка в Codex CLI](https://github.com/obra/superpowers#codex-cli) |

Skills.sh показывает порядок популярности выбранного пакета. В каталоге у `research` около 864 тыс. установок, у `writing-for-agents` около 613 тыс., у `code-review` около 958 тыс. При выборе для этого проекта решающими были текст навыка и его входы, в частности ограничение `...HEAD` у стороннего ревью. [research](https://skills.sh/mattpocock/skills/research) · [writing-for-agents](https://skills.sh/mattpocock/skills/writing-for-agents) · [code-review](https://skills.sh/mattpocock/skills/code-review)

Проектные навыки уже находятся в checkout. Для использования полного личного пакета Matt Pocock в других проектах доступны команды автора. Marketplace обновляет этот пакет при запуске. [Установка автора](https://github.com/mattpocock/skills#installation-30-second-setup) · [Плагины Codex CLI](https://learn.chatgpt.com/docs/plugins)

```bash
codex plugin marketplace add mattpocock/skills
codex plugin add mattpocock-skills@mattpocock
```

Если на другой машине нужен один зафиксированный навык, `gh skill install` поддерживает точный путь и `--pin`. Пример устанавливает только `research` в личную область Codex. Для командной версии храните согласованный навык вместе с его ресурсами, исходной ревизией и лицензией. Marketplace и отдельная копия одного навыка могут дать две записи в `/skills`. [GitHub CLI `gh skill install`](https://cli.github.com/manual/gh_skill_install) · [Обнаружение навыков Codex](https://learn.chatgpt.com/docs/build-skills#where-to-save-skills) · [Лицензия Matt Pocock](https://github.com/mattpocock/skills/blob/fe3b143d813e0d9f0b22531e4e4c5f239745d643/LICENSE)

```bash
gh skill install mattpocock/skills skills/engineering/research \
  --agent codex --scope user --pin fe3b143d813e0d9f0b22531e4e4c5f239745d643
```

## MCP, внешние источники и карта кода

| Средство | Повод подключить | Данные и настройка |
| --- | --- | --- |
| **OpenAI Developer Docs MCP** | Регулярно уточняете поведение Codex, `AGENTS.md`, MCP или плагинов. | Публичный поиск и чтение OpenAI Docs. Сервер подходит для документации Codex. Документация Hermes остаётся у Nous Research. [Docs MCP](https://developers.openai.com/learn/docs-mcp) |
| **Context7** | Нужен быстрый поиск по документации Hermes и библиотекам приложений прямо из запроса. | Индекс `/nousresearch/hermes-agent` доступен. Пробный запрос нашёл команды установки и обновления, при запросе про v0.23.5 ссылки в ответе вели на `main`. Для точных настроек сверяйте тег и CLI целевой версии. В публичный поиск передавайте название продукта и вопрос по его API. [Hermes в Context7](https://context7.com/nousresearch/hermes-agent) · [Руководство Context7 для Codex](https://context7.com/guides/codex-mcp-setup) |
| **`gh` и плагин GitHub** | Появился репозиторий на GitHub и нужны PR, замечания или результаты CI. | Для конкретного PR начать с `gh pr view` и `gh pr checks`. GitHub и Context7 проверены как включённые плагины в ChatGPT. Для работы в CLI проверьте доступность плагина через `/plugins` и прямые MCP-подключения через `codex mcp list`. [GitHub CLI](https://cli.github.com/manual/gh_pr_view) · [Проверки PR](https://cli.github.com/manual/gh_pr_checks) · [Плагины Codex](https://learn.chatgpt.com/docs/plugins) |
| **GitHub MCP Server** | Нужен управляемый список инструментов по PR, issues или CI в CLI. | Для просмотра PR есть удалённая точка `https://api.githubcopilot.com/mcp/x/pull_requests/readonly`. Для нескольких наборов GitHub поддерживает `X-MCP-Toolsets` и `X-MCP-Readonly: true`. Доступ к данным определяется токеном и разрешениями GitHub. [Установка в Codex](https://github.com/github/github-mcp-server/blob/main/docs/installation-guides/install-codex.md) · [Ограничение инструментов](https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md#optional-headers) |
| **CodeGraph v1.6.7** | Часто прослеживаете вызовы и зависимости в Python-исходниках Hermes или приложении на поддерживаемом языке. | Локальный структурный индекс пригодится на checkout приложения. Для текущих YAML и Markdown эффективнее `rg` и `yq`. Вывод MCP попадает в контекст модели. [Языки и подключение CodeGraph](https://github.com/colbymchenry/codegraph/blob/v1.6.7/README.md#supported-languages) |
| **SocratiCode v1.16.2** | Нужен поиск по смыслу через код, Markdown, API и схемы крупного приложения. | Есть гибридный поиск по YAML и Markdown, структурный граф строится по языкам кода. Локальная схема использует Qdrant и Ollama, а размещение индекса и эмбеддингов зависит от конфигурации. Условия выпуска AGPL-3.0 и варианты подключения описаны у автора. [README выпуска](https://raw.githubusercontent.com/giancarloerra/SocratiCode/v1.16.2/README.md) · [Лицензия](https://raw.githubusercontent.com/giancarloerra/SocratiCode/v1.16.2/LICENSE) |
| **Плагин OpenAI Developers** | В отдельной задаче появляется разработка приложения на OpenAI API или Agents SDK. | Даёт процедуры разработки OpenAI API и доступ к подключённой платформе. Для справки по самому Codex подходит документационный MCP из первой строки. [OpenAI Developers для Codex CLI](https://developers.openai.com/learn/developers-codex-plugin) |

Из корня доверенного проекта проверьте список MCP, которые загрузил Codex. [OpenAI Docs MCP](https://developers.openai.com/learn/docs-mcp) · [Настройка MCP в Codex](https://learn.chatgpt.com/docs/extend/mcp#configure-with-the-cli)

```bash
codex mcp list
```

Ниже примеры подключения с учётными данными для отдельных сценариев. Context7 принимает ключ из переменной окружения для личного лимита. Для GitHub показан просмотр PR с токеном из окружения. Храните значения ключей локально. В доверенном проекте записи можно ограничить областью `.codex/config.toml`. [Context7 для Codex](https://context7.com/guides/codex-mcp-setup) · [GitHub MCP для Codex](https://github.com/github/github-mcp-server/blob/main/docs/installation-guides/install-codex.md) · [Конфигурация и область проекта](https://learn.chatgpt.com/docs/config-file/config-basic)

```toml
[mcp_servers.context7]
url = "https://mcp.context7.com/mcp"
bearer_token_env_var = "CONTEXT7_API_KEY"

[mcp_servers.github_pr_read]
url = "https://api.githubcopilot.com/mcp/x/pull_requests/readonly"
bearer_token_env_var = "HERMES_GITHUB_MCP_TOKEN"
```

При проверке карты кода возьмите один checkout приложения. Попросите Codex найти входную точку, проследить вызов до нужного модуля и указать зависимый тест. Сопоставьте ответы с чтением файлов, затем проверьте появление сохранённой рабочей правки в индексе. Так сравнение покажет пользу для ваших задач. Дополнительные варианты Serena и GitNexus уже разобраны в спецификации. [Карта кода для агентов](hermes-dev-profiles-implementation-spec.md#карта-кода-для-агентов)

## Как работать из Codex CLI

Открывайте репозиторий напрямую. Имя `AGENTS.md` позволяет Codex найти инструкции от корня репозитория. Чтобы перечитать изменённую инструкцию в интерактивном режиме, откройте новую сессию. [Загрузка AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md) · [Команды Codex CLI](https://learn.chatgpt.com/docs/cli/reference)

```bash
codex -C /Users/alfa/IdeaProjects/AI/hermes-dev-profiles
```

В интерактивной сессии `/skills` показывает доступные навыки, `$` вызывает выбранный навык, `/plugins` открывает браузер плагинов, `/review` запускает ревью. Для большой задачи можно начать с `/plan`. Для ревью из отдельной команды выберите рабочие изменения. [Навыки Codex](https://learn.chatgpt.com/docs/build-skills#how-codex-uses-skills) · [Плагины Codex CLI](https://learn.chatgpt.com/docs/plugins) · [Команды CLI](https://learn.chatgpt.com/docs/developer-commands?surface=cli)

```bash
codex -C /Users/alfa/IdeaProjects/AI/hermes-dev-profiles review --uncommitted
```

Примеры рабочих запросов.

- «Реализуй базовый этап из раздела 7. Начни с `planner`, `developer`, `reviewer`, `tester`. Сверь выдаваемые файлы и поведение с разделами 3–5».
- «Измени навык `developer`, чтобы он передавал ревьюеру результаты проверок. Используй `writing-for-agents`. Проверь связку навыка и манифеста».
- «Разбери, почему рабочая карточка осталась у `developer`. Сверь логи конкретной карточки и аргументы `kanban_request_review` с исходниками установленной версии Hermes».
- «Проведи ревью рабочего диффа по спецификации. Отдельно прочитай новые файлы из `git status` и укажи только замечания, влияющие на запуск или поведение роли».

### Где хранить настройки

| Место | Что там уместно |
| --- | --- |
| `AGENTS.md` | Короткие правила сопровождения, проверка и ссылки на нужные разделы спецификации. [AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md) |
| `~/.agents/skills/`, личный marketplace Codex | Личные процедуры разработки. `.agents/skills/` в репозитории подходит для общего навыка проекта. Hermes v0.23.5 тоже умеет обнаруживать этот каталог в доверенном checkout, поэтому общий навык должен подходить обоим клиентам. [Поиск навыков Codex](https://learn.chatgpt.com/docs/build-skills#where-to-save-skills) · [Поиск навыков Hermes](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/skills.md#project-local-skills) |
| `profiles/<role>/skills/`, `.hermes/skills/` | Поставляемые навыки роли и проектная процедура сопровождения Hermes соответственно. [План поставки](hermes-dev-profiles-implementation-spec.md#3-какие-навыки-написать) |
| `~/.codex/config.toml`, доверенный `.codex/config.toml` | Личные или проектные параметры Codex, MCP и политика их инструментов. У профилей Hermes собственный `config.yaml`. [Слои настроек Codex](https://learn.chatgpt.com/docs/config-file/config-basic) · [Поставка Hermes](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profile-distributions.md) |
| Hooks и автоматизация | Hook подходит для повторяющейся механической проверки, когда уже есть детерминированная команда. Плановые задачи профилей идут через выбранный механизм Hermes из раздела 6. [Расширенные настройки Codex](https://learn.chatgpt.com/docs/config-file/config-advanced) · [Опциональные возможности Hermes](hermes-dev-profiles-implementation-spec.md#6-когда-добавлять-плагины-mcp-hooks-и-cron) |

## Проверки, которые имеют смысл для этого репозитория

| Правка | Достаточная проверка |
| --- | --- |
| Markdown и ссылки | `git diff --check`, чтение изменённого раздела и новых файлов. Для графа в Markdown используйте Mermaid. `mmdc` нужен, когда требуется отдельный SVG или воспроизводимый рендер в CI. [Git diff](https://git-scm.com/docs/git-diff) · [Графы в Markdown](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams) · [Mermaid CLI](https://github.com/mermaid-js/mermaid-cli) |
| Манифест или навык | Чтение YAML через `yq`, проверка `distribution_owned`, frontmatter и наличия файлов. `yamllint` пригодится, если потребуется автоматическая проверка дублирующихся ключей. [yq](https://github.com/mikefarah/yq) · [yamllint](https://yamllint.readthedocs.io/en/stable/configuration.html) |
| Установка или обновление | Штатный `profile install` с отдельным именем, затем `profile update` из того же исходного каталога. Обычное обновление сохраняет действующий `config.yaml`. [Обновление дистрибутивов](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profile-distributions.md) |
| Маршрут Kanban | Запустить затронутый переход в пилоте. Базовый цикл покрывает рабочие правки, назначение ревьюера, возврат на доработку и последующий тест. [Порядок реализации](hermes-dev-profiles-implementation-spec.md#7-порядок-реализации) · [Штатный Kanban](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md) |

Пример локальной проверки поставки из корня репозитория. Временный `HERMES_HOME` изолирует пробный экземпляр. Для проверки обновления после изменения исходников роли используйте тот же временный `HERMES_HOME`. [Документация дистрибутивов](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profile-distributions.md)

```bash
probe_home="$(mktemp -d)"
HERMES_HOME="$probe_home" hermes profile install "$PWD/profiles/planner" --name planner-verify --yes
HERMES_HOME="$probe_home" hermes profile info planner-verify
# После изменения исходников роли и её версии
HERMES_HOME="$probe_home" hermes profile update planner-verify --yes
```

В рамках исследования `yq` прочитал все семь манифестов. На установленном Hermes v0.20.0 в отдельном временном каталоге прошли установка копии `planner` v0.1.0 и обновление до v0.1.1. Содержимое `SOUL.md` и установленная версия совпали с временным источником. Этот прогон покрывает доставку каркаса. Приёмка рабочих ролей и Kanban задана в плане первого этапа. [Приёмка первой версии](hermes-dev-profiles-implementation-spec.md#8-приёмка-первой-версии)
