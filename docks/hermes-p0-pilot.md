# Пробный запуск Hermes Dev Profiles P0

Пилот использует Hermes v0.23.6 на Git-ревизии
`a6d60eda2aa6d0bf59189a79647ca8e35600a141`, именованный вход
`orchestrator` и одну доску Kanban. Версия 1 связывает назначение,
передачу разработчика, одобрение и QA. Проверка доверия в managed worker
происходит до первого запроса к модели. Проверяемые переходы срабатывают
в штатных инструментах Kanban. Используйте отдельные engine, Home и доску.

## Native

Полный путь `P0_ENGINE` должен указывать на выделенный checkout Hermes
указанной ревизии со штатными Python-зависимостями. `P0_PYTHON` указывает
на Python этого окружения. При запуске оставьте `P0_ENGINE` первым в
`PYTHONPATH`.

```sh
export P0_TRIAL="$(mktemp -d /private/tmp/hermes-p0.XXXXXX)"
export HERMES_HOME="$P0_TRIAL/home"
export HERMES_INSTALL_STATE_DIR="$P0_TRIAL/install"
mkdir -p "$HERMES_HOME" "$HERMES_INSTALL_STATE_DIR"
export PYTHONPATH="$P0_ENGINE"
export TERMINAL_ENV=local
./scripts/install-p0-runtime "$P0_ENGINE"
./scripts/install-p0-runtime "$P0_ENGINE" --check
for role in orchestrator developer reviewer tester planner; do
  "$P0_PYTHON" -m hermes_cli.main profile install "$PWD/profiles/$role" --yes
done
"$P0_PYTHON" -m hermes_cli.main -p reviewer skills reset sdlc-review --restore --yes
"$P0_PYTHON" -m hermes_cli.main kanban init
```

Задайте модель и её учётные данные штатным способом для каждой роли.
В пробной установке добавьте к сохранённым конфигам следующие параметры.
Путь должен совпадать с `pwd -P` в корне фактического Git checkout.

- В `orchestrator/config.yaml` установите `platform_toolsets.cli`, `.acp`
  и `.desktop` в `[kanban-intake]`. Перенесите `kanban-intake` из
  `plugins.disabled` в `plugins.enabled`, а `route-profile-tasks` из
  `skills.disabled` в `skills.auto_load`. В
  `plugins.entries.kanban-intake` укажите `board: default` и `workspaces`
  со списком абсолютных путей к пилотным рабочим копиям.
- В `reviewer/config.yaml` заполните
  `dev_profiles_p0.review_bases` как отображение пути в объект
  `{commit: "<полный доверенный SHA>", rules: ["AGENTS.md"]}`.
  Включите только утверждённые правила из этой ревизии. Их рабочие
  копии должны совпадать с утверждёнными байтами. Для checkout без правил
  владелец явно задаёт пустой список `rules`.
- В `tester/config.yaml` заполните `dev_profiles_p0.test_commands`
  как отображение того же пути в точный список согласованных команд.
  Команда выполняется на переднем плане. Её код выхода отражает результат проверки.

```sh
"$P0_PYTHON" scripts/p0 --engine "$P0_ENGINE" doctor
"$P0_PYTHON" -m hermes_cli.main -p orchestrator chat
```

При первом поручении укажите корень, критерии и устойчивый ID, если он
известен. Повтор с этим ID читает принятое назначение. Если поверхность
не передаёт ID исходного события, инструмент связывает попытку с текущим
turn. В другом чате восстановите квитанцию по `card_id`, а при
неизвестном исходе по явно переданному исходному ID. Тот же ID с другим
содержимым требует разбирательства. Именованный чат использует свой
поставляемый плагин и общий Kanban Home.

Оператор ставит QA после одобрения. Каталог и кандидат берутся из
подтверждённой передачи. Повтор команды выдаёт ту же карточку.

```sh
"$P0_PYTHON" scripts/p0 --engine "$P0_ENGINE" --board default qa "$DEV_CARD"
```

Для ручного ревью сначала прочитайте передачу, проверьте указанный кандидат
и запишите фактическое свидетельство. Укажите точные ID передачи и кандидата.

```sh
"$P0_PYTHON" scripts/p0 --engine "$P0_ENGINE" --board default approve "$DEV_CARD" \
  --handoff-run "$HANDOFF_RUN" --candidate "$CANDIDATE_ID" --evidence "$REVIEW_EVIDENCE"
```

Квитанции живут на доске. Храните события и попытки до окончания проверки.
Если обязательная история недоступна, новый допуск требует повторного
ревью. Для утратившего актуальность кандидата оформите новую передачу и
новую карточку QA, сохранив прежние результаты.

### Повтор замечания с ревью

Обновляйте P0 overlay и поставку `reviewer` вместе. При возврате
`kanban_request_changes` записывает `criterion_id` и `finding_id`.
Для того же наблюдаемого дефекта ревьюер переиспользует пару ID.
Первое появление возвращает карточку разработчику. Повтор той же пары
записывает вопрос владельцу и переводит карточку в `blocked` с
`block_kind=needs_input`. Новый дефект того же критерия получает
новый `finding_id` и проходит штатный возврат.

Сценарии с реальными managed worker можно повторить через
`tests/p0_review_return_smoke.py` с переменными Python и loopback-
провайдера из P0 smoke. Укажите внутри `P0_TRIAL` новый путь к Home.
Скрипт сам создаст каталог и установит нужные профили.

```sh
HERMES_HOME="$P0_TRIAL/review-return-home" "$P0_PYTHON" -B tests/p0_review_return_smoke.py
```

### Ручное ревью в Webapp

Подготовьте исходники Hermes с параметром `--webapp` у
`scripts/install-p0-runtime` и пересоберите штатный Webapp из этого
checkout.

```sh
"$P0_PYTHON" scripts/install-p0-runtime "$P0_ENGINE" --webapp
PYTHONPATH="$P0_ENGINE" "$P0_PYTHON" -m hermes_cli.main webapp --build-only
```

В карточке на ревью откройте раздел **Candidate review**.
Сверьте checkout, ID передачи и полный отпечаток кандидата, запишите
фактическое свидетельство и нажмите **Approve candidate**. Поставьте QA
штатной командой `scripts/p0 qa`.

Обычный перенос карточки в **Done** записывает завершение без ручного
одобрения. Допуск QA проверяет событие одобрения и свежие входы кандидата.

В API Kanban поле `p0_candidate_review` в ответе `GET /tasks/{id}`
показывает доступную для ручного ревью передачу. Запрос
`POST /tasks/{id}/candidate-approval?board=…` использует штатную
аутентификацию Dashboard и принимает `handoff_run_id`, `candidate_id`
и `evidence`. Ответ `200` подтверждает запись одобрения в истории карточки.
Ответ `409` сообщает о недоступной или устаревшей передаче. Обычные
операции карточки сохраняют свой контракт.

Для сквозной проверки укажите свежий `P0_TRIAL` с отдельными
`HERMES_HOME` и `HERMES_INSTALL_STATE_DIR`. Укажите Python и
loopback-провайдер как в проверке ниже, а в `P0_PLAYWRIGHT` передайте
абсолютный путь к точке входа модуля Playwright. Если встроенный Chromium
Playwright недоступен, `P0_CHROMIUM` принимает путь к установленному
исполняемому файлу браузера.

```sh
PYTHONPATH="$P0_ENGINE" \
P0_FAKE_LLM="$P0_ENGINE/tests/fakes/fake_llm_provider.py" \
  "$P0_PYTHON" -B tests/p0_webapp_smoke.py
```

## Compose

В корне поставки есть отдельный `compose.p0.yaml` с закреплённым образом,
общим томом Home и локальным backend внутри контейнера. Используйте
проверенный `P0_ENGINE` с подготовленным overlay и существующий
`P0_WORKSPACE` на хосте. Контейнерные роли получают абсолютный каталог
`/workspace`. Предварительно проверьте, что в контейнере доступны его
Git-метаданные. Для первого прогона используйте обычный Git checkout.

```sh
docker compose -f compose.p0.yaml run --rm hermes profile install /opt/dev-profiles/profiles/orchestrator --yes
docker compose -f compose.p0.yaml run --rm hermes profile install /opt/dev-profiles/profiles/developer --yes
docker compose -f compose.p0.yaml run --rm hermes profile install /opt/dev-profiles/profiles/reviewer --yes
docker compose -f compose.p0.yaml run --rm hermes profile install /opt/dev-profiles/profiles/tester --yes
docker compose -f compose.p0.yaml run --rm hermes profile install /opt/dev-profiles/profiles/planner --yes
docker compose -f compose.p0.yaml run --rm hermes -p reviewer skills reset sdlc-review --restore --yes
docker compose -f compose.p0.yaml run --rm hermes kanban init
```

Примените те же настройки к Home контейнера с путём `/workspace`. Запустите
`docker compose -f compose.p0.yaml up -d hermes`. Для CLI используйте
`docker compose -f compose.p0.yaml exec --user hermes hermes hermes -p orchestrator chat`.
Для doctor и QA с пользователем `hermes` вызовите
`/opt/hermes/.venv/bin/python /opt/dev-profiles/scripts/p0 --engine /opt/hermes <команда>`
через `docker compose exec`.

## Обновление и граница доказательства

Штатный `profile update` читает записанный Source и сохраняет локальный
конфиг и учётные данные. Для миграции reviewer перенесите новый раздел
`dev_profiles_p0` и уберите два прежних shell guard из локального конфига.
Проверьте версии, политику и доступные инструменты через doctor и новый
пробный запуск перед переключением. При откате используйте выделенный
Hermes engine и проверенный Source предыдущей версии. Сохраните Home
с историей попыток и квитанций.

Кандидат покрывает объявленные входы, Git HEAD и записи индекса, рабочие
байты, добавления и удаления. Ignored-входы перечисляйте явно. Используемую
цель ссылки включите в область проверки. Для этой версии используется
один репозиторий. Два наблюдения обнаруживают изменения в наблюдавшихся
входах. Общий checkout оставляет возможность изменения и возврата
прежних байтов между проверками. Модель, Git-правила и конфиги пилота
находятся под управлением локального оператора. Граница прав ОС нужна
для запуска кода, которому оператор не доверяет.

Сквозная проверка заменяет модели в пробном Home фиксированным провайдером
на loopback. Она сравнивает фактические вызовы, результаты инструментов и
историю доски. Для прогона возьмите отдельный `P0_TRIAL` после свежей
установки профилей по шагам Native.

```sh
P0_FAKE_LLM="$P0_ENGINE/tests/fakes/fake_llm_provider.py" \
  "$P0_PYTHON" tests/p0_smoke.py
```

Предметные ALFA-пилоты, внешние CI и стенды имеют собственную приёмку.
