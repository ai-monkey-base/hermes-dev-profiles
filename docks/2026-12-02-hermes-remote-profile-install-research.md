# Установка профилей из Git на выбранный сервер Hermes

Проверены штатные способы для Hermes Agent v0.23.5, который используется в `hermes-template`. На момент проверки официальный стабильный релиз GitHub был той же версии. У актуального `main` проверены те же участки CLI, REST и RPC. [Релиз Hermes Agent v0.23.5](https://github.com/NousResearch/hermes-agent/releases/tag/v0.23.5) · [Ревизия `main`](https://github.com/NousResearch/hermes-agent/commit/281f70201eb1b51ef68d8024c6d901a30dd34867)

## Краткий вывод

Для текущего Docker на Mac достаточно **одной команды `docker compose run` с read-only подключением каталога `profiles/`**. Она использует том существующего Compose-проекта и сохраняет в нём установленный профиль. Исходники остаются в Git checkout. Для обновления применяется `profile update` с тем же подключением.

Для удалённого Hermes с доступом по SSH можно выполнить ту же команду на сервере, где уже лежит checkout. Для установки с **одним Git URL роли** сервер может сам клонировать её штатным `hermes profile install`, если `distribution.yaml` находится в корне Git-репозитория этой роли. Если у вас только адрес Webapp и вход с доступом к терминалу, тот же CLI можно вызвать прямо в браузере. В штатном `profile install` аргумента `--server` нет. [Аргументы CLI v0.23.5](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/subcommands/profile.py#L139-L173) · [Терминал Webapp](https://hermes-agent.nousresearch.com/docs/user-guide/desktop#terminal-in-the-webapp)

## Что хранилось в `/opt/data/profile-sources`

При установке из локального каталога Hermes сохраняет его абсолютный путь в `Source`. При `profile update` он повторно читает этот путь. В прежнем гайде `docker compose cp` делал источник доступным внутри контейнера и сохранял его между пересозданиями. Это была техническая копия для локального источника. Рабочий профиль находится отдельно в `/opt/data/profiles/<роль>` и остаётся в томе при любом из способов установки. При установке из Git Hermes запоминает URL и клонирует исходник во временный каталог для каждой установки или обновления. [Выбор источника](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/profile_distribution.py#L227-L285) · [Как записывается `Source`](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/profile_distribution.py#L318-L345) · [Обновление](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/profile_distribution.py#L649-L668)

## 1. Текущий Docker на Mac

Команды выполняются из `/Users/alfa/IdeaProjects/AI/hermes-template`, с тем же именем Compose-проекта, под которым работает Hermes. Здесь `architect` — каталог, который уже есть в репозитории. Для `debugger` замените имя после появления `profiles/debugger/distribution.yaml`.

```sh
cd /Users/alfa/IdeaProjects/AI/hermes-template
docker compose run --rm --no-deps --user hermes --entrypoint hermes \
  -v /Users/alfa/IdeaProjects/AI/hermes-dev-profiles/profiles:/opt/profile-repos/hermes-dev-profiles:ro \
  hermes profile install /opt/profile-repos/hermes-dev-profiles/architect
```

`run` создаёт временный контейнер с тем же томом `/opt/data`. Параметр `--entrypoint hermes` запускает только CLI, поэтому временный контейнер не запускает второй gateway. Параметр `--rm` удаляет временный контейнер после команды. Текущий контейнер при этом продолжает работать. Для нестандартного `HERMES_UID` или `HERMES_GID` сначала сверьте пользователя временного контейнера с владельцем рабочего тома. [Docker Compose `run`](https://docs.docker.com/reference/cli/docker/compose/run/)

После изменения файлов в Git checkout выполните обновление. Временный контейнер должен смонтировать исходник под тем же путём, который Hermes записал при установке.

```sh
docker compose run --rm --no-deps --user hermes --entrypoint hermes \
  -v /Users/alfa/IdeaProjects/AI/hermes-dev-profiles/profiles:/opt/profile-repos/hermes-dev-profiles:ro \
  hermes profile update architect

docker compose exec --user hermes hermes hermes profile info architect
```

`profile info` подтверждает установку в том. Для работы в Webapp или Desktop обновите список профилей. Для нового профиля, который включает `hermes-workflows`, остаётся отдельный шаг запуска плагина. Одноразовая команда обходит стартовый скрипт Compose, поэтому при необходимости дайте ему отработать при следующем запуске основного контейнера. [Поставка Workflows в `hermes-template`](../../hermes-template/docs/usage.md#hermes-workflows-в-docker-compose)

Если профиль установлен ранее с другим `Source`, его `profile update` продолжит читать старый путь. Пример выше предназначен для новых профилей. Для уже установленных сначала проверьте `profile info`; смена источника требует отдельной миграции. Не используйте для этого вслепую `install --force`, поскольку переустановка применяет `config.yaml` из дистрибутива. [Установка и `--force` в v0.23.5](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/profile_distribution.py#L615-L635)

Если операции частые, можно один раз подключить каталог к постоянному сервису в `compose.override.yaml`, после чего использовать короткие `docker compose exec … hermes profile install` и `hermes profile update`. Для разных репозиториев используйте разные постоянные точки монтирования.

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

Добавление постоянного mount применяется при пересоздании сервиса с тем же томом. Для удалённого Docker путь `source` относится к машине, где работает Docker Engine. [Объединение Compose-файлов](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/) · [Bind mounts Docker](https://docs.docker.com/engine/storage/bind-mounts/#considerations-and-constraints)

## 2. Удалённый сервер и общий Git-репозиторий

Если сервер имеет доступ к Git, один раз сделайте checkout на сервере. После этого роль можно установить из любой машины, указав назначение в SSH-команде. В примере `hermes-host` — SSH-адрес, `/srv/hermes-template` — путь к Compose, `/srv/hermes-dev-profiles` — путь к checkout на сервере.

```sh
ssh -t user@hermes-host 'cd /srv/hermes-template &&
  docker compose run --rm --no-deps --user hermes --entrypoint hermes \
    -v /srv/hermes-dev-profiles/profiles:/opt/profile-repos/hermes-dev-profiles:ro \
    hermes profile install /opt/profile-repos/hermes-dev-profiles/architect'
```

Обновление состоит из обновления серверного Git checkout и `profile update architect` с тем же монтированием. Это сохраняет структуру с `profiles/<роль>` и позволяет подключать несколько репозиториев. При наличии постоянного mount команда на сервере сокращается до `docker compose exec --user hermes hermes hermes profile install …`. С Docker context можно выбрать удалённый Docker Engine по SSH. [Docker по SSH](https://docs.docker.com/engine/security/protect-access/#use-ssh-to-protect-the-docker-daemon-socket)

Текущий `scripts/install-profiles.sh --repo … architect` уже принимает локальный путь или Git URL монорепозитория. Он сам переносит снимок роли в постоянный том и сохраняет установленные профили при повторном вызове. Последующее обновление из Git этот скрипт автоматически не делает. Этот путь удобен для разовой установки, когда команда выбирает репозиторий и профиль, но источник остаётся снимком в томе. [Текущий скрипт `hermes-template`](../../hermes-template/scripts/install-profiles.sh)

## 3. Удалённый сервер и один Git URL на роль

`hermes profile install <git-url>` в v0.23.5 запускает обычный неглубокий `git clone` и ищет `distribution.yaml` в корне результата. CLI для профилей не принимает `--subdir` или `--ref`. Подстановка GitHub URL `/tree/…/profiles/debugger` не выбирает вложенный каталог. Поэтому адрес всего `hermes-dev-profiles` для установки отдельной роли не подходит. Поддержку монорепозиториев в каталоге **плагинов** Hermes нельзя переносить на команду установки **профилей**. [Реализация клонирования](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/profile_distribution.py#L227-L285) · [Каталог плагинов](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugin-catalog)

Если нужен Git URL для каждой роли, можно сохранить монорепозиторий как источник разработки и публиковать `profiles/<роль>` в отдельный Git-репозиторий дистрибутива. `git subtree split --prefix=profiles/<роль>` переносит содержимое каталога в корень подготовленной истории. Default branch репозитория дистрибутива должен указывать на эту историю. После такой публикации команды на выбранном сервере выглядят так. [Документация Git subtree](https://github.com/git/git/blob/master/contrib/subtree/git-subtree.adoc#synopsis)

```sh
docker compose exec --user hermes hermes hermes profile install https://git.example.org/hermes/architect.git
docker compose exec --user hermes hermes hermes profile update architect
```

URL выше пример. Для приватного дистрибутива заранее настройте неинтерактивный доступ на чтение к Git в среде, где на сервере выполняется `hermes`. Это самый короткий штатный путь для нескольких серверов после организации публикации. [Git-доступ в v0.23.5](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/_subprocess_compat.py#L468-L499)

## 4. Только адрес Hermes Webapp

| Поверхность | Что поддерживает в v0.23.5 |
| --- | --- |
| Терминал Webapp | Откройте Webapp нужного сервера, войдите и выполните обычный `hermes profile install <git-url>` либо передайте доступный серверу каталог роли. Терминал запускает shell на стороне gateway. В Docker это shell внутри контейнера. [Терминал Webapp](https://hermes-agent.nousresearch.com/docs/user-guide/desktop#terminal-in-the-webapp) · [Обработчик терминала](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/web_routers/webapp.py#L41-L60) |
| `POST /api/profiles` | Создаёт профиль и может клонировать существующий профиль. Аргумента Git URL дистрибутива в запросе нет. [Обработчик создания](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/web_routers/profiles.py#L765-L807) |
| `POST /api/profiles/import` и импорт в Desktop | Принимает путь к архиву профиля на стороне сервера. Это перенос снимка, и операция сама не устанавливает источник из Git URL. [Обработчик импорта](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/web_routers/profiles.py#L1043-L1069) · [Контракт архивов](https://hermes-agent.nousresearch.com/docs/user-guide/profile-distributions#two-ways-to-share-a-profile) |
| WebSocket `/api/ws`, legacy `cli.exec` | Общий RPC может вызвать обычный `profile install` или `profile update` на стороне сервера после авторизации с полным интерактивным доступом. Источник по-прежнему должен быть доступным серверу путём либо Git URL с манифестом в корне. Это интеграция через общий запуск CLI, без отдельного метода установки профиля. [Матрица RPC v0.23.5](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/website/docs/developer-guide/programmatic-integration.md#L84-L105) · [Реализация `cli.exec`](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/tui_gateway/methods_tools.py#L447-L464) |
| Remote Config | Управляет конфигурацией через отдельную плоскость. Документация прямо отмечает, что установка дистрибутива в этом режиме отклоняется. [Remote Config](https://hermes-agent.nousresearch.com/docs/user-guide/remote-config#commands-that-work-on-the-config-file) |
| Marketplace, `bot-drops` | Сторонний плагин для публичных пакетов ботов. Он устанавливает новый профиль из проверенного коммита публичного GitHub или GitLab. В опубликованном формате ограничен состав файлов; приватные пакеты и обновление существующего профиля этим способом не предусмотрены. [Bot Drops в Hermes Marketplace](https://hermes-agent.nousresearch.com/marketplace/bot-drops) |

Для ручной установки по адресу Webapp достаточно терминала и доступного серверу источника. Для автоматизации через тот же адрес клиенту legacy RPC придётся поддерживать вход, одноразовый WebSocket ticket и обработку результата CLI. Для автоматизации `hermes-template` проще использовать уже имеющийся SSH-доступ или канал деплоя. [Webapp ticket в v0.23.5](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/web_routers/webapp.py#L215-L251)

## Что проверено

- На том же Docker-образе в отдельном Compose-проекте с новым томом и выключенной сетью `profile install` и `profile update` успешно доставили тестовый `debugger` из read-only источника. Обновление `0.1.0 → 0.1.1` применило новый `SOUL.md`. Проверено, что `/opt/data/profile-sources` в тестовом томе отсутствовал.
- В том же тесте установка по Git URL временного репозитория с корневым манифестом работала, обновление подтянуло новый коммит. Git URL монорепозитория с манифестом только в `profiles/debugger` получил ошибку `No distribution.yaml at the root`. Публикация через `git subtree` проверена на локальном Git-репозитории, сетевой Git и права приватного сервера в тесте не участвовали.
- `docker compose config` на фактическом `compose.yaml` и временном override подтвердил read-only mount и сохранение определения рабочего тома. Работающий Compose не применял override.
- В изолированном тесте HTTP и WebSocket с маршрутизаторами Hermes v0.23.5, паролем и временным `HERMES_HOME` проверены вход, выдача одноразового ticket и реальный `cli.exec`. Установка и обновление с серверного каталога через `/api/ws` изменили версию и `SOUL.md`. Локальные `config.yaml` и `.env` сохранились. Это подтверждает связку Webapp → RPC → CLI в тестовом приложении. В рабочий Webapp установки для проверки не отправлялись, встроенный терминал проверен по коду и документации.
- В том же изолированном приложении проверены загрузка архива и REST-импорт нового профиля. Импорт применил `SOUL.md`. Повторный импорт с тем же именем вернул HTTP 400. [Загрузка файла](https://github.com/NousResearch/hermes-agent/blob/v0.23.5/hermes_cli/web_routers/uploads.py#L22-L55)
