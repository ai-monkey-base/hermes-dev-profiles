# Графы Workflows и штатный Kanban

Графы поставляются из `profiles/<роль>/workflows/library/` через
`distribution_owned` той же роли.

| Профиль | Граф | Как запускается |
| --- | --- | --- |
| `profile-maintainer` | [profile-maintenance-audit](../profiles/profile-maintainer/workflows/library/profile-maintenance-audit.json) | Из согласованного аудита профилей по процедуре сопровождения. |
| `planner` | [plan-change](../profiles/planner/workflows/library/plan-change.json) | С карточки `plan_only` или `plan_delivery` через связанный запуск Workflows. |
| `devops` | [observe-delivery](../profiles/devops/workflows/library/observe-delivery.json) | С карточки `observe_ci` для заданного объекта CI и полного SHA. |

Для аудита подключите плагин по [руководству сопровождения](../hermes-profile-maintenance-guide.md).
Для `planner` и `devops` применяйте [настройку формального планирования и CI](hermes-delivery-workflows.md).
Она связывает граф с принятой карточкой и сохраняет `run_id` при продолжении.
Межпрофильные шаги используют согласия в `workflow_team.json` целевых
профилей. Обычные поручения выполняются через [штатный Kanban](../README.md#базовый-цикл-kanban).

## Переход на штатный Kanban

1. Сверьте Source через `hermes profile info <роль>`. Для уже записанного
   `profiles/<роль>` используйте [обычное обновление](../README.md#обновление-профиля).
   Если записан удалённый путь, сначала завершите активные карточки и
   сохраните состояние Hermes Home. Сохраните локальный `config.yaml`,
   затем установите проверенный `profiles/<роль>` через штатный
   `hermes profile install <источник> --force`. Эта команда заново
   поставляет `config.yaml`. Восстановите согласованные локальные настройки
   и сверьте версию, Source и историю карточек. [Поведение установки в Hermes v0.23.6](https://github.com/NousResearch/hermes-agent/blob/a6d60eda2aa6d0bf59189a79647ca8e35600a141/hermes_cli/profile_distribution.py#L615-L666)
2. Для обычной доски задайте `kanban` в CLI, ACP и Desktop у
   `orchestrator`. В его локальной конфигурации отключите `kanban-intake`
   и уберите `route-profile-tasks` из `skills.auto_load`. У `planner`
   выберите штатные `kanban` и `skills`. Сохраните модель и настройки среды.
3. Если локальный конфиг `reviewer` ещё вызывает снятый `review_guard.py`,
   уберите только относящиеся к нему записи shell hooks. Откройте свежий
   сеанс и проверьте назначение задачи и установленные навыки.

При работе с сохранёнными запусками используйте прежние карточки и их
снимки графов. Для переключения и отката ревизий с одинаковыми путями
Source используйте [процедуру миграции](hermes-source-migration.md).
