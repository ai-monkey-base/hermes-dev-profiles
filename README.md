# Профили Hermes для разработки

Семь профилей Hermes Agent в `profiles/`. Каждый каталог роли содержит
`distribution.yaml` и `SOUL.md` с названием роли. Поле `distribution_owned`
перечисляет файлы, которые Hermes устанавливает из дистрибутива.

## Установка профилей

Команды выполняются из корня репозитория.

```sh
PROFILE_REPO="$(pwd -P)"
for role in planner analyst architect developer reviewer tester devops; do
  hermes profile install "$PROFILE_REPO/profiles/$role" || break
done

hermes profile list
```

После локальной настройки модели профиль можно запустить из рабочего
каталога приложения, например `hermes -p reviewer chat`.

## Обновление профиля

Hermes запоминает абсолютный путь к исходному каталогу роли. Обновите этот
Git checkout до нужной ревизии и примените изменившийся профиль.

```sh
hermes profile update reviewer
hermes profile info reviewer
```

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
