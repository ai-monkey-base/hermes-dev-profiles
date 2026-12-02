# Как установить `debugger` командой `hermes profile install debugger`

Имя `debugger` в этой команде — относительный путь к каталогу профиля. Откройте терминал нужного Hermes и перейдите в каталог, в котором виден `debugger/distribution.yaml`. В Docker каталог профилей подключается к сервису один раз. Для другой готовой роли подставьте имя её каталога вместо `debugger`.

## 1. Подготовьте `profiles/debugger` на Mac

В `hermes-dev-profiles` роль `debugger` приведена здесь как пример. Создайте `profiles/debugger` с тремя файлами. Если дистрибутив уже готов, переходите к шагу 2.

```text
profiles/debugger/
├── distribution.yaml
├── SOUL.md
└── config.yaml
```

Сохраните манифест первой версии в `profiles/debugger/distribution.yaml`.

```yaml
name: debugger
version: "0.1.0"
description: Воспроизводит ошибки и проверяет их причину
hermes_requires: ">=0.23.5"
distribution_owned:
  - SOUL.md
  - config.yaml
```

- `name` задаёт имя установленного профиля. В примере это `debugger`.
- `version` задаёт версию дистрибутива. При следующем изменении поставки поднимите её до `0.1.1`.
- `description` кратко описывает назначение роли.
- `hermes_requires` задаёт минимальную версию Hermes, на которой рассчитана эта поставка.
- `distribution_owned` перечисляет файлы и каталоги поставки. Пути считаются относительно `profiles/debugger/`. Например, если добавите `skills/reproduce-bug/SKILL.md`, укажите `skills/reproduce-bug`. [Поля манифеста Hermes](https://hermes-agent.nousresearch.com/docs/reference/profile-commands#distribution-manifest-distributionyaml)

В `SOUL.md` опишите ответственность роли.

```markdown
# Debugger

Воспроизведи ошибку, найди её причину и сообщи, какой проверкой она подтверждена.
```

В `config.yaml` задайте инструменты профиля.

```yaml
platform_toolsets:
  cli: [terminal, file, skills]
skills:
  write_approval: true
```

## 2. Один раз подключите репозиторий к Docker

Рядом с `/Users/alfa/IdeaProjects/AI/hermes-template/compose.yaml` создайте `compose.override.yaml` с таким содержимым. Compose автоматически прочитает оба файла. [Объединение файлов Compose](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/)

```yaml
services:
  hermes:
    volumes:
      - type: bind
        source: ../hermes-dev-profiles/profiles
        target: /opt/profile-repos/hermes-dev-profiles
        read_only: true
        bind:
          create_host_path: false
```

Примените подключение. Compose пересоздаст сервис при первом применении настройки и подключит существующий том с данными Hermes.

```sh
cd /Users/alfa/IdeaProjects/AI/hermes-template
docker compose up -d --wait hermes
```

## 3. Установите `debugger` в терминале Hermes

Откройте [Webapp нужного сервера](http://127.0.0.1:9120/) и его встроенный терминал. В текущем Docker этот терминал выполняет команды внутри контейнера. [Терминал Hermes Webapp](https://hermes-agent.nousresearch.com/docs/user-guide/desktop#terminal-in-the-webapp)

```sh
cd /opt/profile-repos/hermes-dev-profiles &&
hermes profile install debugger
```

Подтвердите установку после просмотра манифеста. Hermes прочитает `/opt/profile-repos/hermes-dev-profiles/debugger/distribution.yaml` и установит профиль в `/opt/data/profiles/debugger`. Команда `hermes profile info debugger` покажет `Version: 0.1.0` и `Source: /opt/profile-repos/hermes-dev-profiles/debugger`. После этого выберите `debugger` в списке профилей. Для уже установленной роли используйте шаг 4. [Команда установки](https://hermes-agent.nousresearch.com/docs/reference/profile-commands#hermes-profile-install)

Для Hermes на другом сервере подключите checkout, доступный Docker Engine этого сервера, и откройте его Webapp.

## 4. Обновите установленный профиль

На Mac измените `profiles/debugger/SOUL.md` и поднимите `version` в манифесте до `"0.1.1"`. Подключённый каталог уже содержит новые файлы. В терминале того же Hermes выполните команды ниже.

```sh
hermes profile update debugger &&
hermes profile info debugger
```

Hermes прочитает сохранённый `Source` и покажет `Version: 0.1.1`. Штатное обновление сохраняет локальный `config.yaml`, сессии и учётные данные. Если новая версия меняет настройки модели, инструментов или плагинов, перенесите нужные параметры в установленный профиль. [Команда обновления](https://hermes-agent.nousresearch.com/docs/reference/profile-commands#hermes-profile-update)

Если в будущем `debugger` понадобится `hermes-workflows`, включите плагин в установленном конфиге профиля. При следующем старте основного контейнера Compose установит выбранный плагин. [Настройка Workflows в `hermes-template`](../../hermes-template/docs/usage.md#hermes-workflows-в-docker-compose)
