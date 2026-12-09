# Как Hermes связывает профили в рабочий процесс

**Дата среза — 1 декабря 2026 года.** Пилотная версия проекта и актуальный стабильный релиз upstream совпадают: Hermes Agent v0.23.5, коммит `a428f5344f777ccafe389c79d5b09384abef1437`. Заметки релиза датированы 27 ноября, публикация в GitHub — 28 ноября в 03:20 UTC. Для проверки расхождений использован также снимок upstream `main` от 1 декабря, коммит `88c2c67ce9f375a1df0b99ff6b2fa5fccbb7466d`. [Релиз][release] · [GitHub Releases API][release-api] · [Снимок main][main]

## 1. Как Hermes исполняет текущий процесс

Для Hermes семь ролей — установленные именованные профили, которым можно назначать карточки. У каждого профиля свои настройки, `SOUL.md`, навыки, память и сессии. Профили одного окружения видят общую доску. Диспетчер в Gateway берёт готовую карточку, загружает конфигурацию назначенного профиля и запускает worker с рабочим каталогом, набором инструментов профиля и идентификатором задачи. На карточке автоматически доступны инструменты её жизненного цикла. Путь к рабочей копии выбирается отдельно от домашнего каталога профиля. [Профили][profiles] · [Общий каталог досок][board-root] · [Диспетчер и инструменты профиля][dispatch] · [Окружение worker][spawn]

Схема процесса находится в разделе 4 спецификации. Mermaid служит для чтения человеком. Исполняемый граф появляется при постановке задач на доску. В её SQLite-базе `tasks` хранит карточки с назначением, `task_links` хранит рёбра «родитель → ребёнок», `task_runs` хранит попытки и результаты, `task_events` хранит историю переходов. Правила выбора ветки задают навыки и действия оператора. Установка профиля доставляет правила роли и навыки, а карточки создаются отдельно для каждого запроса. Для обычной задачи цепочка до результатов теста укладывается в три карточки. [Граф в спецификации](hermes-dev-profiles-implementation-spec.md#граф-работы-ролей) · [Схема базы][db-schema] · [Дистрибутивы профилей][distributions] · [Команды пилота](../README.md#базовый-цикл-kanban)

| Карточка | Как работа попадает к следующей роли |
| --- | --- |
| Вход и план — `planner` | `plan-delivery` читает цель и критерии, создаёт связанную карточку `developer` и завершает план. В сложном случае он создаёт только нужные карточки `analyst` и `architect`. Архитектор ждёт аналитика, если дизайн зависит от критериев. Итоговый `planner` ждёт все подготовительные карточки, которые понадобились. [Навык планировщика](../profiles/planner/skills/plan-delivery/SKILL.md) |
| Реализация и ревью — одна карточка, `developer` → `reviewer` | Разработчик явно указывает `reviewer="reviewer"` в `kanban_request_review` и передаёт кандидата и проверки. Встроенный диспетчер ревью по умолчанию запускает назначенный профиль с `sdlc-review`. `kanban_request_changes` возвращает ту же карточку исходному разработчику, восстанавливая проверку зависимостей. При одобрении `kanban_complete` закрывает карточку. [Историческая инструкция developer](https://github.com/ai-monkey-base/hermes-dev-profiles/blob/921d3265278b7987ec2e1ad4a653c665ca7ac24b/profiles/developer/skills/implement-change/SKILL.md) · [Навык ревьюера](../profiles/reviewer/skills/review-candidate/SKILL.md) · [Передача на ревью][review] · [Запуск ревью][review-spawn] · [Возврат][changes] |
| Тест — `tester` | После одобрения оператор создаёт карточку с родителем из цикла реализации и ревью. Локально тестировщик сверяет абсолютный каталог и полный кандидат `worktree-v1` до и после прогона. Для dev-стенда он привязывает результат к фактически проверенной версии, когда её можно установить. Функциональный дефект записывается с `test_outcome: failed`, затем оператор создаёт связанную карточку `planner`. Основанием для `devops` служит отдельный запрос владельца и результаты ревью и теста. [Навык тестировщика](../profiles/tester/skills/verify-candidate/SKILL.md) · [Навык DevOps](../profiles/devops/skills/release-readiness/SKILL.md) · [Команды пилота](../README.md#базовый-цикл-kanban) |

Зависимость `parents` или `kanban_link` означает «дождаться», поэтому ранний ребёнок остаётся в `todo` и становится доступен для запуска после завершения предпосылок. При нескольких родителях они работают как совместное условие. `kanban_show()` показывает тело задачи, связи, комментарии и историю попыток. Для каждого завершённого родителя worker получает `summary` и `metadata` последнего успешного запуска, с резервным чтением старого `result`, если это нужно. Это снимок результата, поэтому данные, которые могли измениться, проверяют повторно. Например, статус `done` сам по себе не выражает смысл `review_outcome: approved` или `test_outcome: passed`. Эти поля и `candidate` задаёт проект. Ядро также принимает `archived` как удовлетворённую зависимость при пересчёте готовности, а контекст выдаёт результаты родителей в статусе `done`. Для передачи после одобрения важны оба условия, статус и результат. [Пересчёт готовности][ready] · [Чтение карточки][show] · [Результаты родителей][parent-context] · [Контракт передачи Hermes][handoff]

Конкретный пример из сохранённого прогона этапа 2. У итогового плана `t_c57de48d` два прямых родителя, аналитик `t_30983d57` и архитектор `t_b1eb23e8`. Архитектор также зависит от аналитика. Поэтому план получает и `metadata.criteria`, и `metadata.decision`. Карточка разработки `t_96b426b2` зависит от итогового плана и читает его передачу. Если разработчику нужны детали более раннего решения, план должен их перенести, дать ссылку на исходную карточку или добавить прямую зависимость, когда работа действительно ждёт этот результат. На своей доске связи можно посмотреть через `hermes kanban show <ID> --json`, а передаваемый контекст — через `hermes kanban context <ID>`. [Контекст worker][parent-context] · [CLI просмотра][show-cli]

Встроенные инструкции worker учитывают два способа ревью. Если к реализации уже привязана отдельная карточка ревью, QA или выпуска, worker должен завершить стадию через `kanban_complete` и тем самым освободить зависимую карточку. Для принятого в проекте ревью на той же карточке действует `kanban_request_review`. Поэтому заранее создавать карточку `tester` как прямого ребёнка реализации в текущей схеме рискованно: обе инструкции начнут конкурировать за переход разработчика. Возврат тестового дефекта оформляется как новая карточка с зависимостью от завершившегося теста, что сохраняет историю и не образует цикл в графе зависимостей. [Инструкции worker][worker-prompt] · [Историческая инструкция developer](https://github.com/ai-monkey-base/hermes-dev-profiles/blob/921d3265278b7987ec2e1ad4a653c665ca7ac24b/profiles/developer/skills/implement-change/SKILL.md) · [Цикл проекта](hermes-dev-profiles-implementation-spec.md#4-workflow-на-одной-доске-hermes-kanban)

## 2. Какие есть способы связать профили

| Способ | Что обеспечивает Hermes | Когда подходит проекту |
| --- | --- | --- |
| **Динамический граф из навыка роли** | `kanban_create` задаёт существующий профиль, навыки, каталог, родителей и ключ идемпотентности. `kanban_link` добавляет новую предпосылку. Доска сохраняет граф и результаты. | Текущая схема. Планировщик добавляет только нужную экспертизу, оператор разрешает переходы, где важны кандидат и среда. [Схема инструментов][create-tool] · [Навык планировщика](../profiles/planner/skills/plan-delivery/SKILL.md) |
| **Заранее построенный граф через CLI или Dashboard API** | Оператор или скрипт может создать обычные карточки и рёбра, передать `--parent` несколько раз и использовать `--idempotency-key`. При повторном создании с тем же ключом возвращается ID существующей неархивной карточки. | Для повторяемой последовательности с известными входами. Отдельная карточка ревью возможна как другой процесс: доработка, повторная проверка кандидата и решение о переходе потребуют явной процедуры. Для текущего процесса полезнее повторно использовать команду постановки теста после одобрения. [CLI][create-cli] · [Идемпотентное создание][idempotency] · [REST API][rest] |
| **Штатная декомпозиция Triage** | `kanban.auto_decompose` по умолчанию включает встроенный LLM-декомпозер. Он использует описания установленных профилей и `auxiliary.kanban_decomposer`, предлагает одну уточнённую карточку или дочерний граф. При fan-out запись графа атомарна. Исходная карточка ждёт результатов и затем возвращается назначенному оркестратору. `kanban.orchestrator_profile` выбирает её владельца после fan-out. Его навыки и `SOUL.md` для LLM-декомпозиции не загружаются. В ручном режиме тот же декомпозер доступен через `kanban decompose`. | Подходит для первичного разбора свободного запроса. Для задач с фиксированным правилом ревью, каталогом и операторским допуском лучше предсказуемый вход с `--assignee planner --skill plan-delivery`. [Режимы декомпозиции][auto] · [Применение графа][decompose-graph] |
| **Штатный Kanban Swarm v1** | `hermes kanban swarm` атомарно создаёт закрытую корневую карточку с общими заметками, параллельных исполнителей, отдельного проверяющего всех результатов и итогового исполнителя, который ждёт проверяющего. У CLI v0.23.5 повторяемый синтаксис `--worker 'PROFILE:TITLE[:SKILL,SKILL]'` и параметры `--verifier`, `--synthesizer`. Пример в документации с `--workers` расходится с парсером. В CLI этой версии для Swarm также нет аргумента `--workspace`, хотя внутренний Python-вызов его принимает. | Для параллельного исследования или аудита с общей проверкой и синтезом. Схема Swarm создаёт отдельную карточку проверяющего, поэтому прямого соответствия текущему циклу разработки у неё нет. [Схема Swarm][swarm] · [CLI][swarm-cli] · [Пример в документации][swarm-doc] |
| **Делегирование в сессии** | Встроенный `delegate_task` возвращает результат родительской сессии. Опциональный официальный плагин `advanced-delegation` добавляет `delegation.backend: profile_routes` и аргумент `profile`. Тогда подагент использует модель, навыки, `SOUL.md`, учётные данные и настройки терминала выбранного профиля. Для дочернего агента внутри Kanban работа привязана к запуску родительского worker, а Kanban-инструменты скрыты от делегированного ребёнка. | Для коротких консультаций и независимых чтений внутри одной роли. Если нужен собственный ID карточки, журнал передачи, ожидание решения человека или штатное повторное ревью, подходит связь карточек. [Срок жизни делегирования][delegate-kanban] · [Официальный плагин на закреплённой ревизии][advanced-delegation] · [Доступность Kanban-инструментов][tool-scope] |
| **Отдельный JSON-workflow** | Плагин сообщества `hermes-workflows` принимает файл графа, запускает узлы под реальными именованными профилями и хранит свой журнал запуска. Переходы задаёт файл. | Для автономного отчёта, повторяемого исследования или процесса, которому нужны собственные условные ветви и отображение DAG в Desktop. Встраивание в текущий SDLC требует перенести контракт передачи между ролями. [Каталог v0.23.5][plugin-catalog] · [Грамматика плагина][plugin-grammar] |
| **Локальная автоматизация поверх доски** | CLI поддерживает JSON и `watch`, Dashboard API — поток событий и операции над карточками. Подписка `notify` только сообщает, `notify+wake` дополнительно ставит ход в очередь агента, `wake` инициирует только ход. Ход начинается в живой сессии с доступным Gateway, поэтому событие пригодно как сигнал перечитать карточку. | Если ручная передача повторяется достаточно часто, начать с одной команды, которую оператор вызывает сам после одобрения. Фоновая обработка оправдана при устойчивой нагрузке и требует идемпотентности и сверки фактического результата. [CLI][create-cli] · [REST API][rest] · [Режимы доставки][notify] |

Дополнительный штатный навык **Dynamic Workflow** входит в каталог опциональных навыков. Он делит работу на волны, сохраняет манифесты и промежуточные файлы и использует `execute_code` для детерминированных этапов, а `delegate_task` для пачек подагентов. Сам скрипт `execute_code` не вызывает `delegate_task`. Сохранённые файлы помогают продолжить разбор, но навык не создаёт Kanban-карточки и не добавляет делегированию автоматическое восстановление после перезапуска процесса. Это средство для массового параллельного анализа в рамках сессии. [Dynamic Workflow на v0.23.5][dynamic]

У Triage есть настройка `kanban.auto_promote_children: false`, которая отключает немедленный пересчёт готовности при декомпозиции. На пробе следующий обычный `kanban list` перевёл ребёнка без родителей из `todo` в `ready`. Поэтому для обязательного допуска нужна явная точка ожидания или создание дочерней карточки после решения оператора. [Декомпозиция][decompose-graph] · [Пересчёт в list][list-ready]

## 3. Шаблон Kanban и отдельный JSON-workflow

В v0.23.5 в SQLite уже есть `workflow_template_id` и `current_step_key`. Они зарезервированы под будущую маршрутизацию. Диспетчер v1 выбирает следующую роль по назначению и фактическим рёбрам карточек. У `kanban list` есть фильтры `--workflow-template-id` и `--step-key`. В примере `kanban create` те же флаги перечислены, а парсер v0.23.5 возвращает для них `unrecognized arguments`. Схемы штатного инструмента и API создания этих параметров не содержат. `GET /workflow` возвращает встроенный список колонок и матрицу ручных переходов. [Схема SQLite][workflow-db] · [Справка Hermes][workflow-doc] · [Пример CLI][workflow-create-doc] · [Парсер CLI][create-cli] · [Схема инструмента][create-tool] · [API создания][create-api] · [Матрица колонок][workflow-source] · [API матрицы][workflow-api]

На зафиксированном `main` файлы парсера, матрицы переходов и Swarm совпадают с v0.23.5 по Git blob SHA. В инструкции worker сохранено правило выбора между отдельной карточкой и ревью на той же карточке. [Матрица на main][main-workflow] · [Парсер на main][main-parser] · [Swarm на main][main-swarm] · [Инструкции на main][main-worker]

### Как подключается `hermes-workflows`

Это отдельный движок из каталога сообщества. В v0.23.5 каталог закрепляет версию 1.4.13, коммит `9d84714f00b7afd7fb69fdecc96139b956a6f37f`. Манифест заявляет Hermes от 0.21.4. После установки и включения `hermes-workflows` профиль-инициатор получает инструмент `workflow`. Его `graph_path` принимает абсолютный путь к локальному JSON. `validate` выполняет статическую проверку, `save` сохраняет процесс в библиотеку, `run` принимает тот же файл или имя из библиотеки. В каждой целевой роли файл `workflow_team.json` разрешает инициатора через `accept_from`. Для узла с `profile` плагин через `hermes -p <профиль> chat … --oneshot` открывает сессию под настройками этого профиля. Официальный `advanced-delegation` для такой маршрутизации не требуется. [Каталог v0.23.5][plugin-catalog] · [Установка и команды][plugin-market] · [Аргумент graph_path][plugin-grammar] · [Тест маршрутизации профиля в upstream][plugin-team]

Например, отдельный файл `planning-check.workflow.json` мог бы содержать безопасную для пробного запуска цепочку чтения без выдачи задач в Kanban.

```json
{
  "name": "planning-check",
  "nodes": [
    {
      "id": "requirements",
      "type": "agent",
      "profile": "analyst",
      "goal": "Выведи в JSON проверяемые критерии. Запрос: лимит 0 выдаёт пустой результат. Положительные лимиты сохраняют поведение."
    },
    {
      "id": "design",
      "type": "agent",
      "profile": "architect",
      "after": ["requirements"],
      "goal": "Предложи подход по критериям аналитика. Выведи решение и ограничения в JSON."
    }
  ]
}
```

`after` задаёт ожидание и передаёт результаты прямых родителей в контекст, `inputs` выбирает нужные поля, `when` задаёт условия, `gate` ждёт ответа оператора. Граф запуска сохраняется как `graph.json` вместе с событиями и результатами узлов в собственном каталоге `workflows/`. Плагин включает представление DAG для Hermes Desktop. Узлы живут в отдельных one-shot сессиях, поэтому назначение профиля само по себе не создаёт Kanban-карточку, её `workspace_path`, историю попыток или контекст владельца карточки. Текущие навыки вызывают `kanban_show()` без ID и завершают работу API карточки, поэтому для прямого запуска понадобятся процедуры, которые принимают входы узла и возвращают структурированный результат. Возврат на доработку требует отдельного решения. На исследованной ревизии исполнение `rework` отклоняется при запуске, даже если описание поля прошло синтаксическую проверку. [Грамматика и rework][plugin-grammar] · [Состояние и восстановление запуска][plugin-operations] · [Навык планировщика](../profiles/planner/skills/plan-delivery/SKILL.md) · [Навык ревьюера](../profiles/reviewer/skills/review-candidate/SKILL.md)

Для визуального редактирования в Marketplace также есть `hermes-workflow` (Workflow Studio) и `visual-workflow`. Это отдельные плагины сообщества со своим представлением и исполнением узлов. Для задачи о переиспользуемом файле с именованными профилями предметнее проверенный по исходникам контракт `hermes-workflows`. [Workflow Studio][plugin-studio] · [Visual Workflow][plugin-visual]

## 4. Что выбрать для этого репозитория

Для пилота подходит один общий Kanban, `planner` как вход и разбиение сложной задачи, ревью на карточке `developer` с явно заданным `reviewer`, операторская постановка `tester` после одобрения и передача дефекта обратно как новой карточки `planner`. Этот набор использует штатный диспетчер, зависимости и аудит Hermes. Согласованные тестирование и выпуск остаются привязаны к проверенному кандидату и запросу владельца. [Спецификация](hermes-dev-profiles-implementation-spec.md#4-workflow-на-одной-доске-hermes-kanban) · [Пилот](../README.md#базовый-цикл-kanban)

Если постановка тестовой карточки станет заметным повторяющимся шагом, достаточно одной локальной операторской команды поверх `hermes kanban show --json` и `hermes kanban create --json`. Она проверяет статус, одобрение и полный ожидаемый кандидат последнего завершённого ревью, берёт подтверждённый каталог, принимает сценарий от оператора и создаёт одну связанную карточку. При повторе можно использовать стабильный ключ из ID карточки разработки и ID одобрившего запуска. Для dev-стенда входом остаётся адрес и известная версия развёртывания. Такой подход обходится возможностями текущей доски и сохраняет за оператором решение о допуске к тесту. [Чтение истории в CLI][show-cli] · [Идемпотентное создание][idempotency] · [Порядок тестирования](../profiles/tester/skills/verify-candidate/SKILL.md)

Если нужен шаблон в Git для запуска именно текущего SDLC, достаточно хранить воспроизводимую входную команду и оставить разветвление в `plan-delivery`. При необходимости запускать произвольный заранее описанный порядок и видеть DAG в Desktop стоит сначала проверить отдельный JSON-граф из двух ролей и одного операторского допуска. Для перевода полного SDLC потребуется доказать передачу того же кандидата, возврат на доработку и восстановление после остановки. Одновременно запускать одну разработку через два движка не следует, иначе появятся две очереди и два владельца переходов. [Порядок пилота](../README.md#базовый-цикл-kanban) · [Операции JSON-движка][plugin-operations]

## 5. Граница проверки

В сохранённой SQLite-базе этапа 2 подтвердились связи аналитика, архитектора, итогового плана и разработки, а также поля `criteria` и `decision` в завершённых попытках. На временной доске v0.23.5 карточка с двумя родителями оставалась в `todo` до завершения обоих, затем стала `ready`. `kanban context` показал оба результата с JSON-метаданными. Повторный запуск `swarm` с тем же ключом вернул прежние ID. В SQLite у этой пробы пять карточек и пять рёбер ожидаемой формы.

Во второй временной доске переход на ревью назначил `reviewer`, штатный захват и возврат отправили тот же ID обратно `developer`, а карточка QA, созданная после закрытия ревью, получила `review_outcome: approved` и кандидат второй попытки. Отдельно воспроизведены пересчёт `ready` после `auto_promote=False` и отказ CLI принять флаги шаблона у `create`.

Пробы выполнялись через штатный CLI и локальные функции Hermes на временной доске. Новый сквозной прогон с моделью, установка и запуск плагинов, отрисовка графа в Desktop и запуск на dev-стенде в исследование не входили. Выводы о движке `hermes-workflows` опираются на закреплённый каталог, исходную документацию и тесты upstream. [Приёмка пилота](hermes-dev-profiles-implementation-spec.md#8-приёмка-первой-версии) · [Тесты маршрутизации upstream][plugin-team]

[release]: https://github.com/NousResearch/hermes-agent/releases/tag/v0.23.5
[release-api]: https://api.github.com/repos/NousResearch/hermes-agent/releases/latest
[main]: https://github.com/NousResearch/hermes-agent/commit/88c2c67ce9f375a1df0b99ff6b2fa5fccbb7466d
[profiles]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profiles.md#how-it-works
[distributions]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profile-distributions.md
[db-schema]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db.py
[board-root]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db.py#L401-L412
[dispatch]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db_dispatch.py#L2587-L2606
[spawn]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db_dispatch.py#L2685-L2765
[review]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db.py#L3259-L3343
[review-spawn]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db_dispatch.py#L2143-L2153
[changes]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db.py#L3408-L3475
[ready]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db.py#L2036-L2095
[show]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/tools/kanban_tools.py#L682-L711
[parent-context]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db_context.py#L157-L194
[handoff]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#recommended-handoff-evidence
[worker-prompt]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/agent/prompt_builder.py#L263-L298
[create-tool]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/tools/kanban_tools_schemas.py#L386-L454
[create-cli]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_parser.py#L160-L247
[idempotency]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#idempotent-create-for-automation--webhooks
[rest]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#rest-surface
[auto]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#auto-vs-manual-orchestration
[decompose-graph]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db_graph.py#L90-L167
[list-ready]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban.py#L419-L444
[swarm]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_swarm.py#L106-L251
[swarm-cli]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_parser.py#L222-L233
[swarm-doc]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#kanban-swarm-topology-helper
[delegate-kanban]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#kanban-vs-delegate_task
[advanced-delegation]: https://github.com/NousResearch/hermes-official-plugins/blob/610da681bc9d1ce86b7ce600ace33d3e614d09c9/advanced-delegation/README.md
[tool-scope]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/tools/kanban_tools.py#L74-L105
[notify]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#delivery-modes
[dynamic]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/optional-skills/autonomous-ai-agents/dynamic-workflow/SKILL.md
[workflow-db]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_db.py#L820-L828
[workflow-doc]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#forward-compatibility
[workflow-create-doc]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/kanban.md#L937-L954
[create-api]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/plugins/kanban/dashboard/plugin_api.py#L412-L438
[workflow-source]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban_workflow.py
[workflow-api]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/plugins/kanban/dashboard/plugin_api.py#L1623-L1628
[main-workflow]: https://github.com/NousResearch/hermes-agent/blob/88c2c67ce9f375a1df0b99ff6b2fa5fccbb7466d/hermes_cli/kanban_workflow.py
[main-parser]: https://github.com/NousResearch/hermes-agent/blob/88c2c67ce9f375a1df0b99ff6b2fa5fccbb7466d/hermes_cli/kanban_parser.py
[main-swarm]: https://github.com/NousResearch/hermes-agent/blob/88c2c67ce9f375a1df0b99ff6b2fa5fccbb7466d/hermes_cli/kanban_swarm.py
[main-worker]: https://github.com/NousResearch/hermes-agent/blob/88c2c67ce9f375a1df0b99ff6b2fa5fccbb7466d/agent/prompt_builder.py#L265-L315
[show-cli]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/kanban.py#L474-L506
[plugin-catalog]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/plugin-catalog/hermes-workflows.yaml
[plugin-market]: https://hermes-agent.nousresearch.com/marketplace/hermes-workflows
[plugin-grammar]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/references/grammar.md
[plugin-team]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/tests/test_11_integration_team.py
[plugin-operations]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/references/operations.md
[plugin-studio]: https://hermes-agent.nousresearch.com/marketplace/hermes-workflow
[plugin-visual]: https://hermes-agent.nousresearch.com/marketplace/visual-workflow
