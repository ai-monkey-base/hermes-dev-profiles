# Устройство профилей и перенос guard-политики в Hermes

Дата: 2026-12-11. Ревизия репозитория: `6cc14a8` (рабочее дерево содержит
незакоммиченные правки `config.yaml` + `version` во всех девяти профилях).
Движок: `/Users/alfa/.local/share/hermes-template-native/engine`,
Hermes Agent v1.0.0 (2026.9.24), local `2e0157dd9307`.

Документ отвечает на два вопроса: как устроена поставка профилей и что из
`guard.md` реально переносится в этот стек, а что нужно заменить нативными
рычагами. Все утверждения проверены чтением кода движка и живыми вызовами
детекторов (см. раздел «Как проверялось»).

---

## 1. Как устроен репозиторий

Девять профилей: `analyst, architect, developer, devops, orchestrator,
planner, profile-maintainer, reviewer, tester`.

Файл профиля и его роль:

| Файл | Что задаёт | Кто читает |
|---|---|---|
| `SOUL.md` | постоянная ответственность и границы роли | системный промпт |
| `config.yaml` | провайдер, `platform_toolsets`, `skills.*`, `mcp_servers`, `plugins.enabled`, `tools.*` | движок при старте |
| `distribution.yaml` | `name`, `version`, `description`, `hermes_requires`, `distribution_owned` | `hermes profile install/update`, `scripts/check-profile-sources` |
| `skills/<name>/SKILL.md` | повторяемая процедура роли | загрузка навыков |
| `workflow_team.json` | `accept_from`: кто вправе запускать этот профиль как узел графа | `hermes-workflows` (`wfcommon.py`) |
| `mcp/*.json` | заготовка описания MCP-сервера для ручной установки | человек/документация |
| `workflows/library/*.json` | сохранённые графы профиля | `workflow action=library` |

Общие навыки лежат в `shared/` (четыре: `route-workflows`,
`resolve-repo-context`, `run-verification`, `macos-terminal`) и копируются в
профили; расхождение ловит `scripts/sync-route-workflows.py` (сейчас копии
идентичны). Манифесты и owned-пути проверяет
`scripts/check-profile-sources <revision>`.

Наблюдения по составу:

- `workflow_team.json` есть у `analyst`, `architect`, `devops`, `planner` и
  объявлен в их манифестах. У `developer`, `reviewer`, `tester`,
  `orchestrator`, `profile-maintainer` его нет и в `distribution_owned` он не
  указан. При этом `docks/2026-12-08-…` фиксирует рабочий путь
  `orchestrator → developer → reviewer`, а `wfcommon.py:773-784` отказывает
  узлу с `profile:` без `accept_from`. То есть developer/reviewer как узлы
  графа сейчас недоступны по конструкции, а не по ошибке вызова.
- `orchestrator/SOUL.md:16` ссылается на инструмент `orchestrator_submit` и
  навык `route-profile-tasks`, удалённый в `11c0fa7`. Висячая ссылка.
- `reviewer/SOUL.md` предписывает `sdlc-review`, но навык объявлен с
  `requires_toolsets: [kanban]` и `environments: [kanban]`, а у reviewer
  `cli: [terminal, file, skills]` и `kanban` выключен (`hermes -p reviewer
  tools list` → `✗ disabled kanban`). Навык не появляется в
  `skills list --enabled-only`: роль предписывает недоступную процедуру.
- Установленный `profile-maintainer` содержит устаревшую копию
  `validate-profile-workflows` (ссылки на `scripts/p1 audit-context` и
  `tests/p1_smoke.py`, удалённые в `11c0fa7`); репозиторная копия уже
  исправлена, но `profile update` после исправления не запускался.

---

## 2. Плоскость доставки: что реально доезжает до установки

Это главный ограничитель всех предложений ниже.

`hermes_cli/profile_distribution.py::_copy_dist_payload`:

```python
if name == "config.yaml" and preserve_config and (target / "config.yaml").exists():
    continue
```

`preserve_config=True` для `hermes profile update`; `--force-config` —
единственный способ перезаписать. Совпадает с текстом `hermes profile update
--help`.

Следствия, проверенные на месте:

1. `platform_toolsets`, `plugins.enabled`, `hooks`, `approvals`,
   `security.*`, `mcp_servers` из репозиторных `config.yaml` **не
   применяются** к существующим профилям. Установленные `analyst` и
   `developer` имеют
   `cli: [browser, code_execution, computer_use, file, mobile_device, skills,
   terminal, video, vision, workflows, mcp-project-files, …]` против
   репозиторных `[file, skills]` и `[terminal, file, skills, mcp-*]`.
2. У установленных профилей есть чужие MCP-серверы
   (`mcp-server-filesystem` из `hermes-designer-profiles/.studio/…`,
   `mcp-postgres_*`), которых нет в репозитории.
3. Версии расходятся: репозиторий `reviewer 0.6.9` / `developer 0.7.12`,
   установлено `0.6.8` / `0.7.11` (Installed `2026-12-11T13:00:58Z`).

Поэтому политика должна ехать по путям, которые перезаписываются всегда:
`skills/`, `SOUL.md`, `workflow_team.json`. Всё, что живёт только в
`config.yaml`, требует явного шага применения (`--force-config` или
адресный `hermes config set`), и это надо писать в процедуре сопровождения,
иначе изменение «согласовано, но не действует».

---

## 3. Сопоставление `guard.md` с движком

`guard.md` описывает `guard_core.py`, `.harness/gates.json`,
`harness doctor --guard-log`. Ни одного из этих артефактов нет ни в
репозитории, ни в `~/.hermes`, ни в движке. Ниже — нативные аналоги.

| Функция `guard.md` | Нативный аналог в Hermes | Состояние в профилях |
|---|---|---|
| 1. Деструктивные команды и обходы | `approval/detection/patterns.py` (`detect_dangerous_command`, `detect_hardline_command`), деобфускация ANSI/shell-tokens | работает без настройки |
| 2. Политика Git (`VCS-PUSH-01..06`, `vcs.mode`) | `approval/detection/remote_vcs.py` + `approvals.deny` + `approvals.{single_query,cron,unattended}_mode` | `approvals.deny: []` во всех профилях |
| 3. Защита харнесса от агента | `security.protected_instruction_files` (default `true`, басимена `agents.md, claude.md, soul.md, .cursorrules`) + `security.protected_instruction_extra_patterns` | extra-паттерны пусты |
| 4. Границы ролей, Maker–Checker | `platform_toolsets` на роль, `workflow_team.json.accept_from`, run-id ownership в `kanban_*`, схемы `kanban_request_review/changes` | toolsets в репозитории узкие, но не применены; `accept_from` неполон |
| 5. Минимальные права MCP | `platform_toolsets: mcp-<server>` + `mcp_servers.<name>.tools.include/exclude` | include/exclude не задан нигде в репозитории |
| 6. Гигиена контекста и аудит | `read_file` offset/limit, `_LARGE_FILE_HINT_BYTES = 512_000` (подсказка, не блок), `post_tool_call`/`pre_tool_call`, `skills.disabled`, `hermes skills opt-out` | аудит-лога нет; сокращение навыков не сделано |

### Что из `guard.md` в этом движке не работает

Проверено живыми вызовами:

- `git push` без аргументов → `detect_remote_writes` = `[]`. Если upstream
  смотрит в `main`, пуш в защищённую ветку не детектируется.
- `git push --delete origin feat/x` и `git push origin --delete feat/x` →
  `[]`. `--delete` не попадает ни в `dangerous`, ни в `remote_write`.
- `git push -u origin feat/x` и `git push --tags` → `[]`.
- `detect_remote_writes` ловит: пуш в `main/master` (в том числе
  `git -C repo push origin main`), `--all`, `--mirror`, `gh pr merge`,
  `gh api` write, `gh release create`.
- `unbounded_log_read` (>20 КБ) отсутствует: `_LARGE_FILE_HINT_BYTES` =
  512 000 и это только подсказка модели.
- `guard-audit.jsonl` и `harness doctor --guard-log` отсутствуют.

Вывод: пункты 1, 2, 3 и 5 из `guard.md` достижимы, пункт 6 — только
частично (нет аудита и лимита на чтение логов), пункт 4 — только
структурно (наборами инструментов и допусками), без ролевых fence-проверок
в рантайме.

---

## 4. Предложения по улучшению

Приоритет: сначала то, что закрывает реальные пробелы и доезжает до
установки, затем стоимость контекста, затем гигиена.

### 4.1. `approvals.deny` — набор правил вместо `guard.md` VCS-политики

Проверенный набор (15 опасных кейсов блокируются, 14 безопасных проходят):

```yaml
approvals:
  deny:
    - "git push --force*"
    - "git push -f*"
    - "git push --delete*"
    - "git push --mirror*"
    - "git push --all*"
    - "git reset --hard*"
    - "git clean -fd*"
    - "git clean -fdx*"
    - "rm -rf /*"
    - "gh pr merge*"
    - "gh release delete*"
    - "git tag -d*"
```

Почему именно так:

- deny-globs проверяются **до** yolo и `mode: off`
  (`approval/gate.py::_user_deny_block`, `_floor_verdict`), то есть это
  единственный рычаг, который нельзя обойти настройкой сессии.
- Совпадение идёт по нормализованным вариантам команды, поэтому
  `g\it p\ush --force` и `cd repo && git push --delete origin feat/x`
  блокируются (проверено).
- `git push --force*` намеренно перекрывает и `--force-with-lease`:
  осознанный выбор в пользу запрета.
- `rm -rf /*` блокирует любое удаление абсолютного пути, включая
  `rm -rf /tmp/build` — это цена закрытия `rm -rf /`; относительные пути
  (`./build`, `node_modules`, `~/Library/Caches`) проходят.
- Ложных срабатываний на текст коммита нет: `git commit -m 'docs: explain
  why git push --force is dangerous'` проходит. Не использовать широкий
  `git *push*`: он ловит `git commit -m '… git push …'` и одновременно
  пропускает `git -C repo push origin main`.

Размещение: в `config.yaml` **терминальных** ролей — `developer`, `tester`,
`devops`, `profile-maintainer`. У `analyst`, `architect`, `planner`,
`orchestrator`, `reviewer` нет `terminal`, и правило там не сработает
(deny применяется только к терминалу и `execute_code`).

Дополнительно, для неинтерактивных запусков:

```yaml
approvals:
  single_query_mode: deny
  cron_mode: deny
  unattended_mode: deny
```

Дефолты уже `deny`; явная фиксация в поставке защищает от чужого
`approve` в локальном конфиге.

### 4.2. `security.protected_instruction_extra_patterns` — защита поставки

Басимены `agents.md`, `claude.md`, `soul.md`, `.cursorrules` защищены
всегда (по настоящему пути и по нормализованному имени, NFC+casefold).
Не защищены: `SKILL.md`, `distribution.yaml`, `workflow_team.json`. Гейт
требует подтверждения человека на каждую запись и fail-closed без
человеческого канала.

```yaml
security:
  protected_instruction_extra_patterns:
    - "SKILL.md"
    - "distribution.yaml"
    - "workflow_team.json"
```

Важно: включать **не всем**. `profile-maintainer` по роли правит
`SKILL.md` и манифесты — ему этот гейт сделает штатную работу невозможной.
Разумный набор: `developer`, `reviewer`, `tester`, `devops`, `planner`,
`orchestrator`, `analyst`, `architect`. В `profile-maintainer` оставить
только `soul.md`-защиту по умолчанию.

### 4.3. `workflow_team.json` для developer/reviewer/tester

Без этого узлы графа с этими профилями отказывают на входе. Минимум по
текущему потоку:

```json
{"accept_from": ["planner", "orchestrator"]}
```

для `developer`, `reviewer`, `tester`; файл добавить в `distribution_owned`
соответствующих манифестов. `devops` и `planner` уже имеют `["planner"]` —
уточнить, должен ли `orchestrator` запускать `devops`.

Проверка: `workflow action=validate` с абсолютным `graph_path` из профиля
инициатора плюс негативный кейс с непрописанным инициатором.

### 4.4. Сокращение поверхности инструментов

Репозиторные `platform_toolsets` узкие и правильные; проблема — они не
применяются. Два пути:

- при применении `--force-config` принять, что локальные MCP и модель
  будут перезаписаны — значит перед этим сохранить локальный `config.yaml`
  и перенести нужное в поставку;
- либо применять адресно: `hermes -p <role> tools disable <toolset>` для
  каждого лишнего набора (browser, code_execution, computer_use, vision,
  video, mobile_device, mcp-project-files) — это пишет в `config.yaml`
  профиля, но не трогает остальное.

Для `developer` дополнительно ограничить MCP-поверхность: у `context7`,
`playwright`, `postgres_*` не задан `tools.include/exclude`. Пример:

```yaml
mcp_servers:
  playwright:
    tools:
      exclude: [browser_evaluate, browser_run_code]
```

`postgres_*` уже `enabled: false`, но остаются в `platform_toolsets` —
убрать их оттуда, чтобы имена не висели в списке инструментов.

### 4.5. Стоимость контекста

- `developer`: 60 строк в `skills list` (≈53 включённых навыка),
  `reviewer` — 48, `analyst` — 54. Значительная часть — builtin
  (`apple`, `creative`, `productivity`, `email`, `research`, …), к роли
  отношения не имеющая.
- Рычаги: `hermes -p <role> skills opt-out --remove` (прекращает seeding
  и удаляет неизменённые builtin), `skills.disabled` /
  `skills.platform_disabled.cli` (точечно), `skills.index_desc_limit: 60`
  (уже дефолт).
- `skills.auto_load` уже используется (`reviewer: review-candidate`,
  `tester: verify-candidate, run-verification`, `planner: plan-delivery`,
  `devops: release-readiness`) — удачный приём, стоит распространить на
  `developer` (`run-verification`, `resolve-repo-context`).
- `tools.tool_search.enabled: "off"` стоит у `orchestrator`, `planner`,
  `devops`, `profile-maintainer`. Для `developer` с шестью MCP-серверами
  дефолт `auto` полезнее: бридж убирает холодные инструменты из
  массива инструментов.

### 4.6. Гигиена инструкций (доезжает всегда)

Так как `skills/` и `SOUL.md` перезаписываются при обновлении, всё
инвариантное лучше держать там:

- убрать из `orchestrator/SOUL.md` ссылки на `orchestrator_submit` и
  `route-profile-tasks`;
- в `reviewer/SOUL.md` либо убрать `sdlc-review`, либо добавить `kanban` в
  `platform_toolsets.cli` reviewer и `reviewer` в `accept_from`;
- в `developer/SOUL.md` (или `run-verification`) зафиксировать порядок
  «сначала `git status --short` и `git diff --check`, затем тесты, затем
  `kanban_request_review`» — это заменяет `WF-TRANS-01..04` без рантайм-кода;
- в каждом навыке, который может менять Git, одной строкой запретить
  `git push --force`, `--delete`, `--mirror`, `reset --hard` и `clean -fd`
  со ссылкой на `approvals.deny` — модель видит причину отказа, а не
  просто «blocked».

### 4.7. Плагины и хуки: только по явному поручению

- `security-guidance` (bundled, 25 правил) установлен, но **не включён**
  ни в одном профиле (`hermes plugins list` → `not enabled`). В
  warn-режиме он бесплатен по риску и добавляет предупреждение в результат
  записи; в блокирующем (`SECURITY_GUIDANCE_BLOCK=1`) режет запись.
  Кандидат для `developer` в warn-режиме.
- Shell-хуки (`hooks.pre_tool_call`, `fail_closed: true`) — единственный
  способ получить `guard-audit.jsonl`-подобное поведение и проверки,
  которых нет в движке. Но: без `--accept-hooks`,
  `HERMES_ACCEPT_HOOKS=1` или `hooks_auto_accept: true` хук не
  регистрируется, а gateway/cron его молча пропустят. Плюс
  `hooks_auto_accept: true` разрешает запуск произвольных команд из
  конфига — для поставки это надо решать отдельно, а не «по умолчанию».
- `plugins.enabled` — opt-in: плагин, положенный в
  `~/.hermes/profiles/<role>/plugins/`, без записи в `plugins.enabled` не
  загрузится, а запись живёт в сохраняемом `config.yaml`.

Поэтому полноценный аналог `guard_core.py` (ролевые fence-проверки,
MCP-01..03, `guard-audit.jsonl`) в виде плагина **не доедет** штатным
`profile update`; реализовывать его имеет смысл только вместе с явной
процедурой включения.

---

## 5. Порядок применения

1. `approvals.deny` + `approvals.*_mode` в `config.yaml` четырёх
   терминальных ролей; поднять `version`.
2. `security.protected_instruction_extra_patterns` в восьми ролях (кроме
   `profile-maintainer`).
3. `workflow_team.json` для `developer`, `reviewer`, `tester` +
   `distribution_owned`.
4. Правки `SOUL.md`/навыков (висячие ссылки, Git-дисциплина).
5. Применение: `hermes profile update <role>` для всего, что в
   `skills/`/`SOUL.md`/`workflow_team.json`; для конфига — адресные
   `hermes config set` или `--force-config` после сохранения локального
   `config.yaml`.
6. Сокращение навыков (`skills opt-out`) — отдельной карточкой, чтобы не
   смешивать с политикой.

---

## 6. Как проверялось

- Инвентаризация: `git status --short`, `git log`, `find`, чтение всех
  `distribution.yaml` и `config.yaml`.
- Сверка owned-путей и версий: `scripts/check-profile-sources HEAD`
  (нужен Python 3.14 и `ruamel.yaml` в `PYTHONPATH`;
  `python3` 3.9 из системы падает на синтаксисе движка).
- Синхронность общих навыков: `scripts/sync-route-workflows.py` (расхождений
  нет).
- Живые пробы детекторов на бандл-питоне
  `~/.hermes/tools/python-3.14.9+…/bin/python3` с
  `sys.path` на движок и на `ruamel.yaml`:
  `detect_remote_writes` (14 команд), `_deny_projection_variants`
  (набор globs × 15 опасных × 14 безопасных), варианты обфускации
  `g\it p\ush`, `git -C repo push`, absolute/relative `rm -rf`.
- Чтение кода: `profile_distribution.py::_copy_dist_payload`,
  `plugins_discovery.py::gate_manifest`, `plugins_loader.py`,
  `file_tools_write_guards.py::_protected_instruction_reason`,
  `approval/floors.py::_match_user_deny_rule`,
  `approval/gate.py::_user_deny_block/_floor_verdict/check_execute_code_guard`,
  `agent/shell_hooks.py`, `tools/code_execution_rpc.py`,
  `wfcommon.py` (accept_from, toolsets), `tools/toolsets.py`.
- Установка: `hermes -p <role> tools list --platform cli`,
  `skills list --enabled-only`, `plugins list`, `profile info`,
  `config get security`, `config check`.
