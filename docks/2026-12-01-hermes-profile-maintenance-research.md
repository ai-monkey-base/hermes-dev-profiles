# Нужен ли отдельный профиль для сопровождения дистрибутивов Hermes

**Рекомендация — выделить отдельный профиль `profile-maintainer`.** Обязательное сопровождение нескольких репозиториев требует постоянного исполнителя, который ведёт задачи по поставкам профилей, навыкам и workflow. За основу его процедуры стоит взять существующий `profile-maintenance`: он уже описывает проверку в пробном Hermes home и передачу точного Git-диффа на ревью. [Спецификация, §§3, 5 и 8][spec] · [Проектный навык][maintenance] · [Именованные профили Hermes v0.23.5][profiles]

## Что уже можно делать

В штатном SDLC `developer` реализует согласованное изменение в рабочей копии приложения и передаёт ту же карточку `reviewer`, сохраняя проверяемый кандидат. Для работы над самими профилями спецификация предлагает в доверенной отдельной рабочей копии подключить проектный навык через `hermes -p developer skills trust` и вызвать `/profile-maintenance` по явному запросу из этого checkout. Навык уже задаёт выбор источника, правку `profiles/<role>/`, проверку `distribution_owned`, обновление версии, пробную установку или обновление и отчёт с точным диффом. Набор инструментов `developer` подходит для этой процедуры. Если задача прошла через Kanban, порядок передачи на ревью и тест сохраняется по §4. [SOUL и конфигурация `developer`][developer] · [Набор инструментов `developer`][developer-config] · [Спецификация][spec] · [Проектный навык][maintenance] · [Доверие к проектным навыкам][project-skills]

Улучшения стоит искать в повторяющихся сбоях и ручной доработке, зафиксированных в карточках, результатах проверок и сообщениях владельцев. Для каждого предложения укажите наблюдение, затронутые исходники, минимальное изменение и способ отличить улучшение от регрессии. Например, если ревью дважды вернуло кандидата из-за неполных данных на входе, уточните процедуру передачи и проверьте проблемный сценарий вместе с обычной передачей. Для навыка сравните исходную и новую процедуру на одних и тех же реалистичных запросах и ожидаемых результатах. Проверьте выбор навыка и качество его результата. [Приёмка пилота][acceptance] · [Разрешение имени навыка][project-skills] · [Методика проверки навыков Agent Skills][skill-eval]

## Что дают встроенные механизмы

| Механизм | Применение и граница |
| --- | --- |
| Curator Hermes | Обслуживает жизненный цикл локальных навыков, отмеченных как управляемые, по данным использования. Проектные каталоги исключены из его автоматического обслуживания. Фоновый обзор самообучения — отдельный механизм, который может предложить правку навыка через `skill_manage`. Такие находки подходят как вход для обычного изменения в Git. [Curator v0.23.5][curator] · [Проектные навыки][project-skills] |
| `skills.write_approval: true` | Помещает запись через `skill_manage` в очередь `/skills pending`, из которой владелец видит дифф и принимает или отклоняет запись. Настройка ограничена этим инструментом, а прямые правки через `file` и `terminal` проверяются обычным ревью Git. Для поставляемого навыка предложенный текст переносится в канонический каталог соответствующей роли после просмотра. [Правило одобрения v0.23.5][skill-approval] · [Правила репозитория][repo-rules] |
| `hermes-workflows` 1.4.13 | Плагин выполняет JSON-граф и может ждать ответа в узле `gate`. Поставляемый `dev-role-handoff` даёт план и по выбору владельца запускает оценку выпуска. Реализация, ревью и тест относятся к существующему процессу Kanban. Для дополнительного узла именованной роли его целевой профиль должен разрешить инициатора через `workflow_team.json`. Допуск к узлу действует на запуск графа, а общий `runs_root` доступен для управления всем профилям, которые могут к нему обратиться. Согласование Git-изменения остаётся у ревьюера и владельца. [Манифест плагина на пине Compose][workflow-version] · [Поставляемый граф][graph] · [Допуск целевого профиля][workflow-consent] · [Грамматика][workflow-grammar] · [Граница общего `runs_root`][workflow-operations] |
| Именованный профиль | Отдельный `SOUL.md`, настройки, навыки, память, сессии, расписание и место для учётных данных полезны, когда сопровождающий ведёт свою постоянную работу. Границу доступа к файловой системе задаёт среда исполнения. При необходимости ограничить запись используйте выделенный checkout с нужными правами и отдельный контейнер или пользователя ОС. `terminal.cwd` задаёт стартовый каталог. [Профили и рабочие каталоги v0.23.5][profiles] |

## Репозитории и способ проверки

- **`hermes-dev-profiles`.** Здесь канонические источники семи ролей и граф `profiles/planner/workflows/library/dev-role-handoff.json`. Для изменения поставки зафиксируйте Git-ревизию, объём диффа и версию Hermes. Сверьте YAML, JSON, заголовок `SKILL.md`, фактическое существование путей `distribution_owned` и повышение версии пакета. Для новой поставки проверьте чистый `profile install`, для изменения существующей — установку прежней версии и `profile update` в отдельном `HERMES_HOME` из того же пути источника. Сопоставьте файлы, навыки, инструменты и локальное значение в `config.yaml`. При реальном отзыве разрешения графа проверяйте содержимое установленного `workflow_team.json`: для полной отмены допуска доставьте пустой `accept_from` и проверьте отказ при запуске. Удаление файла из новых исходников может оставить старую установленную копию. [Проектный навык][maintenance] · [Контракт дистрибутивов][distributions] · [Исходники обновления][distribution-copy] · [Проба с `workflow_team.json`][workflow-research]
- **`hermes-template`.** В этом репозитории хранятся Compose, пин плагина и два способа доставки. `install-profiles.sh` пропускает уже установленную роль и пересоздаёт сервис с тем же томом после установки. Штатный `profile update` сохраняет локальный `config.yaml`. Текущий Ansible-маршрут использует `--force-config` и в строгом режиме требует `model.default` и `terminal.cwd`. Для изменения CD проверьте его валидатор и сценарий применения в пробном Compose-проекте. [Локальная установка и CD][template-usage] · [Ansible-задача][template-ansible] · [Валидатор][template-validator] · [Пин и доставка плагина][template-plugin]
- **Другой пакет, например `hermes-comfy-video`.** Владелец и правила берутся из целевого checkout. У видео есть разный путь поставки для генератора и редактора, парное обновление по выбранному коммиту и своя проверка `sh dev/check.sh`. Общий приём переносится через исходники соответствующего пакета. Проверки графа ComfyUI, доступности MCP и реального рендера подтверждаются по отдельности. Для изменений сразу в двух репозиториях фиксируйте две ревизии, отдельные диффы и их порядок применения. [Правила видеорепозитория][video-rules] · [Процедура обновления][video-readme] · [Навык разработки видеопрофилей][video-skill]

Ближайшее расширение `profile-maintenance` — проверка workflow при изменении графа или `workflow_team.json`. Сейчас в навыке перечислены проверки YAML, frontmatter и установки дистрибутива. Для графа начните с `workflow` с `action: validate` на закреплённом плагине. Затем проверьте целевые имена, допуски и видимость графа в сессии инициатора. Для пробы маршрутизации установите роли под именами из JSON в отдельном Hermes home, чтобы `accept_from` проверял нужного инициатора. Изменённую ветку или `gate` проверьте штатным раннером и фиксированными ответами модели. Например, у `dev-role-handoff` ветка `plan_only` должна завершиться без запуска `devops`. Для оценки качества новой инструкции используйте сравнимые прогоны с реальной моделью. Если меняются переходы Kanban, воспроизведите цепочку на пробной доске. [Проектный навык][maintenance] · [Настройка плагина и `validate`][template-usage] · [Допуск целевого профиля][workflow-consent] · [Поставляемый граф][graph] · [Приёмка Kanban][acceptance]

## Как ввести `profile-maintainer`

1. **Назначение роли.** `profile-maintainer` собирает замечания по профилям, навыкам и workflow, проверяет их на исходниках и готовит изменения. Вход каждой задачи — конкретный репозиторий, исходная Git-ревизия и ожидаемый результат. Общую процедуру `profile-maintenance` стоит поставлять с профилем, чтобы она была доступна в разных checkout. Команды и критерии приёмки берутся из правил выбранного репозитория. [Состояние профилей][profiles] · [Проектный навык][maintenance] · [Профильные дистрибутивы][distributions]
2. **Первый сквозной проход.** Проверьте два целевых репозитория на реальных задачах сопровождения. Сопровождающий готовит отдельный diff и результаты пробной проверки для каждого репозитория. `reviewer` или владелец принимает изменения, включая правки к самому `profile-maintainer`. Владелец согласует публикацию по правилам пакета. Для workflow в отчёте отдельно фиксируются условия ветвления и действующие допуски. [Проектный навык][maintenance] · [Правила репозитория][repo-rules] · [Допуск узлов `hermes-workflows`][workflow-consent]
3. **Регулярные проверки.** Структурные проверки выполняет существующий CI на изменениях. Для аудита по расписанию используйте штатный Hermes cron, когда определены периодичность и получатель отчёта. Выход аудита — наблюдение, путь или ID, свидетельство и предложение. Новые задачи cron из дистрибутива поставляются на паузе, ручной пробный прогон предшествует включению. [Штатный cron v0.23.5][cron] · [Профильные дистрибутивы][distributions] · [Критерии расширений проекта][extensions]

## Граница исследования

Проверены правила и рабочие деревья `hermes-dev-profiles` (`HEAD e456dc8`), `hermes-template` (`HEAD e8317af`) и `hermes-comfy-video` (`HEAD 9c5e150`), документация и исходники Hermes v0.23.5, манифест и код закреплённого `hermes-workflows` 1.4.13 (`9d84714f00b7afd7fb69fdecc96139b956a6f37f`). Две первые рабочие копии содержали текущие правки. [Релиз Hermes][hermes-release] · [Манифест плагина][workflow-version]

- Временные установки Hermes v0.23.5 подтвердили доступность `profile-maintenance` у `developer` после `skills trust` из доверенного checkout. До доверия навык отсутствовал, как и во втором профиле без доверия. При запуске того же `developer` из `hermes-template` этот проектный навык также был недоступен. `curator list-unmanaged` показал установленные `implement-change` и `diagnose-bug` как навыки без маркера управления. Проектный навык в этом списке отсутствовал. [Доверие к проектным навыкам][project-skills] · [Жизненный цикл навыков][curator]
- Установка `planner`, `analyst` и `devops` в другом временном Hermes home доставила граф из текущей рабочей копии. Статический `validate` закреплённой версии `wf.py` вернул `ok`. Прошли четыре теста `hermes-dev-profiles`, 29 проверок `hermes-template`, `docker compose config --quiet` и проверка `sources` валидатора `hermes-template`. Этот срез охватывает исходники, пробную установку, обнаружение навыка и структуру графа. Сквозной прогон с моделью и Kanban, Desktop, применение Compose CD и обновление рабочих профилей остались вне проверки. [Грамматика графов][workflow-grammar] · [Проба конфигурации в соседнем исследовании][workflow-research]

[spec]: hermes-dev-profiles-implementation-spec.md
[acceptance]: hermes-dev-profiles-implementation-spec.md#8-приёмка-первой-версии
[extensions]: hermes-dev-profiles-implementation-spec.md#6-когда-добавлять-плагины-mcp-hooks-и-cron
[repo-rules]: ../AGENTS.md
[maintenance]: ../.hermes/skills/profile-maintenance/SKILL.md
[developer]: ../profiles/developer/SOUL.md
[developer-config]: ../profiles/developer/config.yaml
[graph]: ../pilots/p0/profiles/planner/workflows/library/dev-role-handoff.json
[workflow-research]: 2026-12-01-hermes-workflows-profile-configuration-research.md#проверки
[hermes-release]: https://github.com/NousResearch/hermes-agent/releases/tag/v0.23.5
[profiles]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profiles.md#profiles-vs-workspaces-vs-sandboxing
[distributions]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/profile-distributions.md#distribution-owned-vs-user-owned
[distribution-copy]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/profile_distribution.py#L560-L605
[project-skills]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/skills.md#project-local-skills
[skill-approval]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/skills.md#gating-agent-skill-writes-skillswrite_approval
[skill-eval]: https://agentskills.io/skill-creation/evaluating-skills
[curator]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/curator.md#what-agent-created-means
[cron]: https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/user-guide/features/cron.md#no-agent-mode-script-only-jobs
[workflow-version]: https://raw.githubusercontent.com/jacobhausler/hermes-workflows/9d84714f00b7afd7fb69fdecc96139b956a6f37f/plugin.yaml
[workflow-consent]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/wfcommon.py#L724-L785
[workflow-grammar]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/references/grammar.md#gates-and-branches
[workflow-operations]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/references/operations.md#runs-root-identity-and-the-trust-boundary
[template-usage]: ../../hermes-template/docs/usage.md
[template-ansible]: ../../hermes-template/ansible/tasks/profile.yml
[template-validator]: ../../hermes-template/scripts/deploy_validation.py
[template-plugin]: ../../hermes-template/config/workflows/install.sh
[video-rules]: ../../hermes-comfy-video/AGENTS.md
[video-readme]: ../../hermes-comfy-video/README.md
[video-skill]: ../../hermes-comfy-video/.agents/skills/hermes-comfy-dev/SKILL.md
