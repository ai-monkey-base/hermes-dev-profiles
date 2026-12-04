# Профили Hermes для разработки

В `profiles/` находятся дистрибутивы Hermes Agent. Базовый цикл
использует `planner`, `developer`, `reviewer` и `tester`. Поле
`distribution_owned` перечисляет файлы, которые Hermes устанавливает из
каталога роли. Целевая версия пилота — Hermes v0.23.5.

## Установка профилей

Если Hermes работает в Docker, см. [пошаговый гайд по установке и обновлению
профилей в `hermes-template`](docks/hermes-docker-profile-install-guide.md).

На Mac выполните из корня репозитория:

```sh
./scripts/install-profile developer
```

Команда устанавливает роль штатным `hermes profile install`, а затем
устанавливает и включает `hermes-workflows` 1.4.13 для этой роли.
Подставьте имя любого каталога из `profiles/`. Можно повторить команду для
роли, установленной из этого checkout, чтобы добавить плагин после сбоя
загрузки. Существующий профиль и его настройки модели сохраняются.

В новой сессии роли используйте инструмент `workflow` для подготовки и
валидации графов. Общие определения храните в `workflows/library/`
дистрибутива и перечисляйте в `distribution_owned`. Передача шагов другим
ролям выполняется по их разрешениям в `workflow_team.json`.

Для изолированной проверки можно задать отдельный `HERMES_HOME`.
Обычный `hermes profile install` переносит конфигурацию роли и её файлы.
Для установки кода плагина используйте команду выше.

В каждом установленном профиле настройте доступную модель через
`hermes -p <role> model`. Для локальной модели Hermes v0.23.5 требует
фактический контекст сервера от 64 000 токенов. Ревьюер запускается на карточке Kanban с
поставляемым Hermes навыком `sdlc-review`. Если в пробном профиле его ещё
нет, восстановите штатную копию.

```sh
if [ ! -f "$HERMES_HOME/profiles/reviewer/skills/devops/sdlc-review/SKILL.md" ]; then
  hermes -p reviewer skills reset sdlc-review --restore --yes
fi
```

## Обновление профиля

Hermes запоминает абсолютный путь к исходному каталогу роли. Обновите этот
Git checkout до нужной ревизии и примените изменившийся профиль.

```sh
hermes profile update reviewer
hermes profile info reviewer
```

Обычное обновление сохраняет установленный `config.yaml`. Примените новые
`platform_toolsets.cli` и `skills.write_approval` к локальному конфигу роли,
сохраняя параметры модели и среды. Для `reviewer` также перенесите
`skills.auto_load`, `skills.project_discovery` и два хука из
`profiles/reviewer/config.yaml`. Для полной замены конфига есть
`hermes profile update reviewer --force-config`. После полной замены заново
проверьте локальные параметры и доступные инструменты в новой сессии.

### Архитектурный линтер `developer`

Поставка `developer` включает навык `deslop-please` и установщик закреплённого
[релиза v0.2.0](https://github.com/deterministic-machines/deslop-please/releases/tag/v0.2.0).
После установки или обновления профиля выполните команды в той же среде,
где работает его терминал (для локального backend в Docker — внутри контейнера).

```sh
DEVELOPER_CONFIG=$(hermes -p developer config path) &&
DESLOP="$(dirname "$DEVELOPER_CONFIG")/skills/deslop-please/scripts/deslop.py" &&
python3 "$DESLOP" install &&
python3 "$DESLOP" run --version
```

Установщик проверяет SHA-256 архива и размещает бинарник только в каталоге
профиля. Поддерживаются Linux x86_64/arm64 и macOS arm64; сборка Rust не нужна.
Само обновление профиля ничего не скачивает для линтера. Из корня checkout
приложения запустите, например, `python3 "$DESLOP" run --lang python`.
Запуск не обращается к сети. Проверка консультативная, если правила
приложения не требуют иного; CI профиля не меняется.

## Пилот Kanban

Зафиксируйте версию Hermes, ревизию дистрибутивов и исходный `HEAD` приложения.
Инициализируйте доску (`hermes kanban init`) и запустите в отдельном терминале
`hermes gateway run` с тем же `HERMES_HOME`. В терминале оператора перейдите
в корень тестового приложения. В каждой используемой рабочей копии оператор
до передачи на ревью закрепляет согласованный доверенный коммит. В примере
начальный `HEAD` уже проверен владельцем.

```sh
CHECKOUT="$(pwd -P)"
TRUSTED_REVIEW_BASE=$(git -C "$CHECKOUT" rev-parse HEAD)
git -C "$CHECKOUT" update-ref refs/worktree/hermes/review-base "$TRUSTED_REVIEW_BASE"
hermes kanban create "Проверить лимит выдачи" \
  --assignee planner --skill plan-delivery --workspace "dir:$CHECKOUT" \
  --body "Каталог $CHECKOUT. Лимит 0 возвращает пустой результат. Обычный положительный лимит сохраняет поведение. Решение о границах задачи принимает оператор."
```

Для выделенного worktree закрепите доверенный коммит в этом worktree той же
командой. Хук `reviewer` сверяет правила рабочего каталога с закреплённой
версией до запроса к модели и перед одобрением. Если задача меняет сами
правила проекта, владелец отдельно согласует их и закрепляет доверенный
коммит с согласованными правилами. Hermes допускает сбой `pre_llm_call`
без остановки запроса, поэтому проверьте наличие и выполнение хука при
настройке профиля командой `hermes -p reviewer hooks test pre_llm_call`.
Срабатывание на изменённых правилах проверяйте на пробной карточке Kanban.
При одобрении сбой хука блокирует переход.

Если в новом пробном `reviewer` отсутствует встроенный `sdlc-review` и worker
возвращает `kanban_skills_unavailable`, выполните
`hermes -p reviewer skills reset sdlc-review` и возобновите ту же карточку.

Следите за карточкой разработки через `hermes kanban show <id>`. После
одобрения запишите её ID в `DEVELOPMENT_CARD`. Для локального теста возьмите
абсолютное поле `workspace_path` именно этой карточки и результат одобрения. При замечании ревьюера та же карточка возвращается разработчику.

```sh
CHECKOUT=$(hermes kanban show "$DEVELOPMENT_CARD" --json \
  | jq -er '.task | select(.workspace_kind == "dir") | .workspace_path')
hermes kanban create "Проверить одобренный лимит выдачи" \
  --parent "$DEVELOPMENT_CARD" --assignee tester --skill verify-candidate \
  --workspace "dir:$CHECKOUT" \
  --body "Сверить одобренные правки в каталоге разработки. Проверить лимит 0 и обычный положительный лимит через публичный интерфейс приложения."
```

Если целевые файлы изменились после одобрения, сохраните заблокированный тест в истории. Оператор
создаёт связанную карточку для разработчика в том же checkout с исходными
критериями. Разработчик проверяет текущий diff и назначает ревьюера. После
одобрения запишите новый ID в `DEVELOPMENT_CARD` и создайте новый тест по
команде выше. Для новой карточки повторного ревью используйте:

```sh
hermes kanban create "Повторно проверить изменившийся кандидат" \
  --parent "$DEVELOPMENT_CARD" --assignee developer \
  --workspace "dir:$CHECKOUT" \
  --body "Возьми критерии исходной карточки разработки. Проверь текущие правки и передай кандидат на повторное ревью."
```

При функциональном дефекте возьмите ID тестовой карточки и поставьте задачу
`planner` с `--parent "$TEST_CARD" --skill plan-delivery --workspace "dir:$CHECKOUT"`.
Укажите критерий и ожидаемый результат исправления. При проблеме среды
проверьте указанную тестировщиком предпосылку перед продолжением.
Сценарии проверки пилота приведены в [разделе 8 спецификации](docks/hermes-dev-profiles-implementation-spec.md#8-приёмка-первой-версии).

Перед запуском пилота проверьте доступность выбранной модели. Если карточка
перестала продвигаться, откройте `hermes kanban show <id>` и проверьте историю
запусков. Повторы с `rate_limited` идут отдельно от обычного лимита попыток.
При недоступной модели оператор переводит карточку в `blocked` с причиной и
возобновляет её после успешного запроса к модели. `--max-runtime` ограничивает
длительность отдельного запуска карточки.

Для сложной задачи укажите в запросе планировщику, какие требования нужно
уточнить и от каких из них зависит дизайн. Планировщик создаёт подготовительные
карточки и итоговый план с зависимостями. Проверьте через `hermes kanban show`,
что их результаты дошли до карточки разработки.

Если владельцу нужен отчёт о выпуске, задайте `TEST_CARD` с ID прогона и
создайте связанную карточку. Для задачи с PR укажите его URL в тексте карточки.

```sh
hermes kanban create "Подготовить сведения о выпуске" \
  --parent "$DEVELOPMENT_CARD" --parent "$TEST_CARD" \
  --assignee devops --skill release-readiness --workspace "dir:$CHECKOUT" \
  --body "По запросу владельца сверить результаты ревью и теста, указать что готово и как откатить изменение."
```

## Сопровождение дистрибутивов в Hermes

Пошаговое [руководство по сопровождению в Docker](hermes-profile-maintenance-guide.md)
охватывает обновление профилей, подключение MCP и плагинов и установку общих
навыков в `default`.

[`profile-maintainer`](profiles/profile-maintainer/distribution.yaml) ведёт
сопровождение нескольких репозиториев. Для работы передайте ему конкретные
checkout, исходные ревизии и ожидаемый результат. Он проверяет поставки,
графы и навыки, затем передаёт дифф и доказательства на независимое ревью.
Изменения профиля он начинает с Git-поставки. Проверенную версию применяет
в Hermes через записанный `Source`. Локальная настройка оформляется явно.

В Docker установите `profile-maintainer` по [гайду](docks/hermes-docker-profile-install-guide.md)
и подключите `hermes-workflows` по шагу из того же гайда.
В настроенной сессии `profile-maintainer` доступны
`maintain-profile-packages`, `validate-profile-workflows` и
`evaluate-profile-skills`.

Для аудита перечислите в обычном сообщении доступные внутри Hermes каталоги,
профили, навыки или графы и ожидаемый результат. `profile-maintainer` выберет
[`profile-maintenance-audit`](profiles/profile-maintainer/workflows/library/profile-maintenance-audit.json)
для подходящего запроса и передаст в граф ваши ограничения.

В этом репозитории есть и проектный навык для `developer`. Запускайте его
из отдельной ветки или worktree. Штатное доверие применяется к выбранному checkout.

```sh
hermes -p developer skills trust
hermes --cli -p developer chat --in "$(pwd -P)"
```

В чате запустите `/profile-maintenance` и укажите роль и нужное изменение.
Навык сверяет файлы поставки, проверяет их
на отдельном пробном профиле и возвращает точный diff для согласования.

## Выбор workflow по задаче

Дайте задание обычным текстом в чате профиля или назначьте ему карточку
Kanban. `route-workflows` проверит библиотеку назначенного профиля и выберет
граф по назначению, результату и входам. Если нужно решение владельца,
агент задаст вопрос. Существующий ручной запуск через `/wf` доступен в
профилях с Workflows.

Чтобы добавить граф, заполните `meta.description`, `meta.tags` и `meta.params`
в JSON библиотеки и добавьте файл в `distribution_owned`. Для нового профиля
добавьте правило вызова `route-workflows` в `SOUL.md` и внесите
`skills/route-workflows` в манифест. Общая инструкция хранится в
[`shared/route-workflows/SKILL.md`](shared/route-workflows/SKILL.md).
`python3 scripts/sync-route-workflows.py --write` обновляет копии в поставках,
запуск без `--write` проверяет совпадение. [Процедура и приёмка](docks/hermes-workflow-routing-design.md)

### Единый вход через `default`

Напишите рабочее задание в чат `default`. Он сверяет каталог установленных
профилей и их библиотек, выбирает профиль и workflow, затем передаёт исходный
запрос на карточку Kanban. В ответе указывает ID карточки. По этому ID в чате
можно узнать состояние и итог. Workflow запускает его профиль-владелец и
применяет штатные допуски для остальных участников.

Задачи на изменение профилей `default` передаёт `profile-maintainer`,
сохраняя область работы и ограничения из запроса.

Если у исполнителя ещё не настроены модель и провайдер, `default` передаёт
свои модель и провайдер только в параметры этой карточки Kanban.

Установите точку входа из терминала Hermes Webapp в контейнере `hermes-template`.

```sh
/opt/hermes/.venv/bin/python \
  /Users/alfa/IdeaProjects/AI/hermes-dev-profiles/scripts/install-default-routing.py \
  --home /opt/data
hermes -p default skills list --enabled-only
```

Откройте новый чат `default`. Для выбора используются фактически установленные
версии профилей и их графов. После добавления графа в репозитории доставьте его
в профиль штатным `hermes profile update`.

## Исполняемый workflow для `analyst`, `planner` и `devops`

Граф [dev-role-handoff](profiles/planner/workflows/library/dev-role-handoff.json)
поставляется в библиотеку профиля `planner`. Каждый узел содержит инструкцию
роли и схему результата. `workflow_team.json` в профилях определяет допуск к
узлам. Переходы и условия заданы в графе.

```mermaid
flowchart TD
    analysis["analyst · Формулирует критерии"]
    plan["planner · Собирает план и проверки"]
    needs_owner["Вопросы владельцу"]
    release_gate{"Решение владельца"}
    plan_only["План готов"]
    release_readiness["devops · Оценивает готовность кандидата"]

    analysis -->|Критерии и открытые вопросы| plan
    plan -->|Нужно уточнение| needs_owner
    plan -->|План готов| release_gate
    release_gate -->|plan_only| plan_only
    release_gate -->|check_release| release_readiness
```

В JSON поле `profile` задаёт исполнителя, `after` — какие узлы должны
завершиться, `when` — условие запуска, `goal` — инструкцию, а `schema` —
формат результата. Для запущенного workflow плагин рисует схему из JSON на
странице Workflows в Hermes Desktop. Эта страница доступна после установки
[Desktop-компонента плагина](https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/INSTALL.md#desktop-app-machine).
В панели отображаются запуски. Сохранённые графы доступны через действие
`library` инструмента `workflow` в профиле `planner`.

Установите `planner`, `analyst` и `devops` по [гайду для Docker](docks/hermes-docker-profile-install-guide.md),
подставляя имя нужной роли в команду установки. При установке `planner`
Hermes копирует его `config.yaml` и JSON-граф
из `distribution_owned`. На следующем старте Compose увидит `plugins.enabled`,
скачает `hermes-workflows` и подготовит Desktop-компонент. Откройте сессию
`planner` и вызовите `workflow` с `action: library`. Для запуска
`dev-role-handoff` передайте аргументы ниже.

При обычном `hermes profile update` JSON-граф обновляется, а локальный
`config.yaml` сохраняется. В ранее установленном `planner` добавьте
`hermes-workflows` в `plugins.enabled` и `workflows` в список
`platform_toolsets.cli`, сохранив свои настройки.

Границы задачи, путь к рабочей копии внутри Hermes и известные критерии передаются
в `request`. Если уже нужна оценка выпуска, добавьте туда же результаты ревью и
теста одного кандидата, среду, URL PR при наличии и сведения об откате.

```json
{
  "action": "run",
  "from": "dev-role-handoff",
  "run_context": {
    "request": "В /opt/data/workspace/app лимит 0 должен давать пустой результат. Положительные лимиты сохраняют поведение."
  }
}
```

`analyst` передаёт критерии узлу `planner`. При открытых вопросах граф
завершается на плане с вопросами владельцу. При готовом плане владелец отвечает
на `release_gate` через `workflow` с `action: release`, ID запуска и
`gate_id: release_gate`. Ответ `plan_only` завершает граф с планом, а
`check_release` запускает оценку кандидата в `devops`. Реализация, ревью на
той же карточке и тестирование выполняются по [процессу Kanban](#пилот-kanban).

## Расширения для пилота

Для задач, где нужен поиск по символам и вызовам, подключите CodeGraph v1.6.7
к одному checkout в установленном профиле `developer`. Конфигурация, команды
проверки и отключения приведены в [разделе о карте кода](docks/hermes-dev-profiles-implementation-spec.md#карта-кода-для-агентов).

Для существующего GitHub PR используйте карточку `release-readiness` с его
точным URL. `devops` связывает доступные результаты текущего CI с актуальным
SHA. Для публичного PR при отсутствии входа в `gh` доступны опубликованные
проверки через GitHub REST API. Условия для дополнительных MCP, hooks и
расписаний описаны в
[разделе 6 спецификации](docks/hermes-dev-profiles-implementation-spec.md#6-когда-добавлять-плагины-mcp-hooks-и-cron).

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
