# Инструкция по профилям Hermes

## Kanban в нативном Hermes

Постановка из чата, установка и обновление базовых профилей описаны
в [README](README.md#постановка-задачи-из-чата).

### Включить Kanban в Webapp

В открытом Webapp перейдите в **Capabilities → Plugins** и включите
**Kanban**. В боковом меню появится пункт **Kanban**, который открывает доску
**Default**. Настройка сохраняется в текущем браузере.

## Подключить Workflows для аудита поставок

В терминале Mac выполните команду из репозитория профилей:

```bash
cd /Users/alfa/IdeaProjects/AI/hermes-dev-profiles
./scripts/install-profile profile-maintainer
```

Скрипт установит `profile-maintainer` и включит для него закреплённый
`hermes-workflows` 1.4.13. Для профиля, установленного из этого же
checkout, повторный запуск подключает плагин с сохранением настроек модели.

Откройте новую сессию `profile-maintainer` для аудита профилей.
Прежняя схема с подключением Workflows к исполнителям разработки
описана в [истории пилота](docks/hermes-workflow-routing-design.md).
