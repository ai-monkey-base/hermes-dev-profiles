# Инструкция по профилям Hermes

## Kanban и Workflows в нативном Hermes

### Включить Kanban в Webapp

В открытом Webapp перейдите в **Capabilities → Plugins** и включите
**Kanban**. В боковом меню появится пункт **Kanban**, который открывает доску
**Default**. Настройка сохраняется в текущем браузере.

### Установить профиль вместе с Workflows

В терминале Mac выполните команду из репозитория профилей:

```bash
cd /Users/alfa/IdeaProjects/AI/hermes-dev-profiles
./scripts/install-profile developer
```

Вместо `developer` укажите нужную роль из каталога `profiles/`. Скрипт
установит профиль и включит для него закреплённый `hermes-workflows` 1.4.13.
Для профиля, установленного из этой же копии репозитория, повторный запуск
подключает плагин с сохранением настроек модели.

Откройте новую сессию выбранной роли. Инструмент `workflow` позволяет
проверить граф действием `validate` и сохранить его действием `save`.
Для шагов, выполняемых в другом профиле, действуют разрешения принимающей
роли в `workflow_team.json`. [Установка и обновление профилей](README.md#установка-профилей)


---
# Алтернативная установка

```bash
hermes profile install ./profiles/developer
hermes -p developer plugins install hermes-workflows --enable
hermes -p developer plugins doctor hermes-workflows --ci
```
