# Настройка Hermes Workflows для нескольких профилей

**`planner` и `debugger` могут независимо запускать workflow в одном окружении Hermes.** Каждый инициирующий профиль должен видеть код `hermes-workflows` и включить плагин в своих настройках. `HERMES_WORKFLOWS_PROFILE` выбирает один профиль только для стартового скрипта `hermes-template`. Файл `workflow_team.json` можно положить рядом с `SOUL.md` каждой целевой роли и доставить штатным `hermes profile install`. Общий файл в корне `profiles/` плагин не читает. Проверены Hermes Agent v0.23.5 (`a428f534`) и `hermes-workflows` v1.4.13 (`9d84714f`). `debugger` далее используется как пример дополнительного устанавливаемого профиля. [Каталог Hermes][catalog] · [Поиск плагинов][discovery] · [Проверка разрешения][consent] · [Скрипт Compose][compose-install]

## Где включать плагин

- Для `hermes --profile debugger …` Hermes использует `/opt/data/profiles/debugger` как домашний каталог профиля. Штатный `plugins install` размещает пользовательский плагин в `plugins/` активного дома. Менеджер плагинов также выбирается по активному дому, в том числе при обслуживании нескольких профилей одним процессом. Копия в `/opt/data/plugins/hermes-workflows` доступна профилю `default`. Для именованного профиля штатное место установки — `/opt/data/profiles/<name>/plugins/hermes-workflows`. [Выбор дома профиля][cli-profile] · [Каталог установки][plugins-dir] · [Поиск плагинов][discovery] · [Менеджер профиля][manager]
- `plugins.enabled` и `plugins.disabled` читаются из `config.yaml` выбранного профиля. `disabled` имеет приоритет. Настройки плагина помещаются в `plugins.entries.hermes-workflows.settings` того же файла. Например, `runs_root` можно указать отдельно для `planner` и `debugger`. Для явного списка `platform_toolsets.cli` в этом проекте следует добавить ключ `workflows`, сохранив текущие инструменты. Плагин регистрирует инструмент `workflow` именно под этим ключом. При реальном переключении состояния команда `plugins enable` пытается добавить его в сохранённые списки платформ. При декларативной доставке YAML укажите `workflows` явно. Для другого интерфейса проверьте список инструментов соответствующей платформы и профиль сессии. [Активация ядром][activation] · [Настройки плагина][settings-context] · [Ключ инструмента][register] · [Обновление списка CLI][toggle-tools] · [Настройки планировщика](../profiles/planner/config.yaml)
- Профилю, который выступает только целевым узлом, достаточно быть установленным и разрешить соответствующего инициатора. Runner запускает узел как `hermes -p <target> chat --query-file … --oneshot` с настройками целевой роли. Если эта же роль должна запускать собственные workflow, для неё отдельно включают плагин и предоставляют инструмент её сессии. [Проверка разрешения][consent] · [Команда запуска узла][node-spawn]

Compose сейчас использует `HERMES_WORKFLOWS_PROFILE` как одно имя, а при пустом значении выбирает `planner`, если у него уже есть `config.yaml`, иначе `default`. Скрипт проверяет закреплённый Git-коммит копии выбранного профиля и вызывает `plugins enable` на каждом старте. Поэтому смена переменной добавит настройку новому инициатору, а предыдущий сохранит своё состояние. `HERMES_WORKFLOWS_ENABLED=false` пропускает весь этот шаг. Сам gateway в Compose стартует с `--profile default`. Для проверки named-профиля нужен вход в сессию именно этого профиля. [Скрипт Compose][compose-install] · [Команда gateway][compose-service] · [Профильные gateway в Docker][docker-gateway]

Один код можно предоставить нескольким профилям через штатный каталог bundled-плагинов в управляемом образе. Локальная ссылка из каждого `plugins/` на общий checkout тоже работает на уровне обнаружения. В таком случае checkout обслуживается отдельно, а текущая проверка `git rev-parse --show-toplevel` в Compose ожидает корень checkout непосредственно по пути установки профиля. Проектный `./.hermes/plugins/` доступен в отдельном режиме обнаружения. Gateway-сессии загружают плагины через gateway, где проектное обнаружение по рабочему каталогу сессии отключено. Для двух инициаторов проще оставить штатные установки по одному пину в каждом нужном профиле. [Источники поиска][discovery] · [Общее размещение через symlink в Nix][nix-plugins] · [Ссылки и обновление][linked-plugin] · [Проектные плагины в gateway][project-plugins] · [Скрипт Compose][compose-install]

## Где хранить разрешения

Если один и тот же узел с `"profile": "reviewer"` должны запускать `planner` и `debugger`, файл `profiles/reviewer/workflow_team.json` в репозитории и `/opt/data/profiles/reviewer/workflow_team.json` после установки содержат следующий JSON. [Проверка разрешения][consent] · [Тест целевого профиля][team-test]

```json
{
  "accept_from": ["planner", "debugger"]
}
```

Разрешение направлено от целевой роли к инициатору. Если граф из `planner` включает `developer`, а тот связан через `after` с `reviewer`, оба целевых профиля должны принять `planner`. Если отдельно запустить тот же граф из `debugger`, оба должны принять `debugger`. Плагин находит инициатора через активный домашний каталог Hermes с учётом контекста профиля. `settings.profile` служит резервным значением для запуска, где активный дом не указывает именованный профиль. Если резерв не задан, имя инициатора — `default`. `default` допустим в `accept_from`, а явный `profile: "default"` у целевого узла отклоняется. [Разрешение дома][resolved-home] · [Порядок определения инициатора][launcher] · [Валидация резервного имени][settings-profile] · [Проверка графа перед запуском][preflight]

Нативный путь загрузки фиксирован как `<hermes-root>/profiles/<target>/workflow_team.json`. Плагин ищет `config.yaml` и разрешение в папке целевого профиля. Отдельных настроек для пути к общему файлу, наследования от корня `profiles/` и глобального списка разрешений в этой версии нет. Аргумент `team` — метка запуска в `run.json` и в выдаче `list`. `settings.runs_root` или `WF_RUNS_ROOT` позволяют свести журналы и библиотеку в общий каталог, например `/opt/data/workflows`. Профили с доступом к этому каталогу могут читать и управлять размещёнными в нём запусками. `runs_root` не меняет путь к разрешениям, а настройка, указывающая непосредственно на `profiles/`, отклоняется. JSON графа можно централизованно хранить в доступном каталоге и передавать абсолютным `graph_path`. [Путь разрешения][consent] · [Параметр `team`][team-arg] · [Каталог запусков][runs-root] · [Проверка пути][runs-root-validation] · [Чтение графа][graph-path]

## Что доставлять из Git

В каждом целевом дистрибутиве добавьте `workflow_team.json` отдельной строкой в существующий `distribution_owned`. Hermes v0.23.5 копирует перечисленный файл относительно корня дистрибутива в домашний каталог профиля. При обновлении JSON целиком заменяется версией из Git. Локальные добавления к `accept_from` при таком владении не объединяются. Если исходный JSON убрать, старый экземпляр на установленном профиле сохранится. Для отзыва всех разрешений на будущие запуски доставьте `{"accept_from": []}` и проверьте установленный файл. [Отбор файлов поставки][owned-entries] · [Применение поставки][copy-dist] · [Манифест роли](../profiles/reviewer/distribution.yaml)

Новый `config.yaml` с настройками инициатора копируется при установке. Штатный `profile update` сохраняет существующий YAML. `--force-config` заменяет его целиком, включая параметры модели, MCP и наборы инструментов. Для действующего профиля с локальной конфигурацией можно добавить только запись в `plugins.enabled`, нужные `settings` и `workflows` в существующий список CLI. Текущий Ansible-деплой `hermes-template` использует `--force-config` для обновляемых именованных профилей, поэтому настройки инициаторов для этого маршрута следует хранить в исходном YAML. Штатная доставка `workflow_team.json` работает и без `--force-config`. [Обновление профиля][update-dist] · [Ansible-деплой][ansible-profile]

Для разового подключения `debugger` достаточно независимо установить и включить плагин штатным CLI в этом установленном профиле, затем выдать нужные разрешения в дистрибутивах целевых ролей. Для автоматической поставки можно использовать небольшой установочный цикл. Он проходит по уже установленным профилям, которые явно выбрали `hermes-workflows` в своём YAML, и доставляет закреплённый код. Источником выбора инициаторов остаётся конфиг каждого профиля. При чистом запуске CD сначала поднимает базовый сервис, затем устанавливает именованные профили и запускает gateway снова. На первом старте цикл увидит только уже существующие профили и найдёт новые при запуске после их установки. [Загрузка и активация][discovery] · [Порядок Ansible-деплоя][ansible-start]

При централизованной правке один общий Git-файл можно использовать как источник разрешений по целевым ролям. Перед `profile install` и `profile update` из него генерируются отдельные `workflow_team.json`. Изменения вносятся в исходный файл, а валидатор текущего CD требует обычные файлы в поставке и отклоняет символические ссылки. Для текущего проекта отдельные файлы в дистрибутивах решают задачу штатно и сохраняют видимость каждого разрешения у его владельца. [Контракт плагина][consent] · [Копирование перечисленных файлов][owned-entries] · [Валидатор поставки][deploy-validator]

## Проверки

На изолированных профилях с закреплёнными версиями штатный `hermes profile install` скопировал объявленный `workflow_team.json`. `profile update` доставил новый список `accept_from` для `planner` и `debugger`, сохранив локальный `config.yaml`. После удаления файла из исходной поставки обновление сохранило установленную копию. Явный пустой массив при следующем обновлении заменил список. Валидатор `hermes-template` принял пробный дистрибутив с объявленным JSON и заполненными `model.default` и `terminal.cwd` в режиме `validate_distribution(strict=True)`. [Код копирования][copy-dist] · [Код обновления][update-dist] · [Валидатор поставки][deploy-validator]

Изолированная проверка чтения показала, что файл на уровне `profiles/` игнорируется, а локальный файл `reviewer` допускает `planner` и `debugger` и отклоняет `outsider`. Копия плагина в корневом `plugins/` сама по себе не обнаружилась в `debugger`. Раздельное размещение и включение дали независимую загрузку и независимые `settings.runs_root`. В конфигурации с явным `platform_toolsets.cli` регистрация плагина не дала CLI-сессии `workflow` до добавления `workflows`. Объём пробы — установка, обнаружение, конфигурация и допуск узла во временном окружении. Полный CD, запуск графа с моделью и доступность в Desktop или в рабочем gateway остаются за пределами проверки. [Обнаружение][discovery] · [Допуск][consent] · [Разрешение toolset][platform-tools]

[catalog]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/plugin-catalog/hermes-workflows.yaml#L1-L11
[cli-profile]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/main.py#L432-L496
[plugins-dir]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/plugins_cmd.py#L268-L270
[discovery]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/plugins_discovery.py#L190-L219
[manager]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/plugins.py#L895-L914
[activation]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/plugins_discovery.py#L290-L324
[settings-context]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/plugins_context.py#L75-L89
[register]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/__init__.py#L5758-L5767
[toggle-tools]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/plugins_cmd.py#L773-L783
[docker-gateway]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/website/docs/user-guide/docker.md#per-profile-gateway-supervision
[nix-plugins]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/website/docs/getting-started/nix-setup.md#L855-L862
[linked-plugin]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/plugins_cmd.py#L460-L471
[project-plugins]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/website/docs/user-guide/features/plugins.md#L92-L101
[node-spawn]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/wf.py#L8817-L8826
[consent]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/wfcommon.py#L724-L785
[team-test]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/tests/test_11_integration_team.py#L209-L224
[resolved-home]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/wfcommon.py#L264-L280
[launcher]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/wfcommon.py#L703-L725
[settings-profile]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/wfcommon.py#L544-L570
[preflight]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/__init__.py#L3690-L3711
[team-arg]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/__init__.py#L878-L885
[runs-root]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/references/operations.md#runs-root-identity-and-the-trust-boundary
[runs-root-validation]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/wfcommon.py#L496-L541
[graph-path]: https://github.com/jacobhausler/hermes-workflows/blob/9d84714f00b7afd7fb69fdecc96139b956a6f37f/__init__.py#L211-L235
[owned-entries]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/profile_distribution.py#L348-L369
[copy-dist]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/profile_distribution.py#L560-L605
[update-dist]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/profile_distribution.py#L649-L673
[platform-tools]: https://github.com/NousResearch/hermes-agent/blob/a428f5344f777ccafe389c79d5b09384abef1437/hermes_cli/tools_config.py#L572-L621
[compose-install]: ../../hermes-template/config/workflows/install.sh
[compose-service]: ../../hermes-template/compose.yaml
[ansible-profile]: ../../hermes-template/ansible/tasks/profile.yml
[ansible-start]: ../../hermes-template/ansible/deploy.yml
[deploy-validator]: ../../hermes-template/scripts/deploy_validation.py
