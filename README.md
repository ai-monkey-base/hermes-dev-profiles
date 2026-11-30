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
