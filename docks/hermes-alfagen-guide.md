# AlfaGen в профилях Hermes

## Какие модели доступны

10 декабря 2026 года запрос `GET /evc-api/models` с вашего Mac и с предоставленным ключом вернул HTTP 200 и четыре ID:

- `EVC-Com-model`
- `VIP-DRCBS-Kimi-K3.1-Pro`
- `VIP-DRCBS-model`
- `VIP-EVC-DeepSeek-V4.1-Flash`

Для `VIP-EVC-DeepSeek-V4.1-Flash` AlfaGen также вернул обычный ответ и потоковый вызов инструмента через `POST /evc-api/chat/completions`. В потоковом запросе с инструментом использован `reasoning_effort: low`. Изолированный профиль Hermes v1.0.0 с этой настройкой вызвал `read_file`, передал результат модели и вернул содержимое тестового файла.

`VIP-DRCBS-Kimi-K3.1-Pro` видна в каталоге. В проверке Chat Completions AlfaGen вернул HTTP 500 как с потоком, так и без него. Для потокового запроса сервер указал HTTP 404 от внутреннего LiteLLM. Контрольный запрос к VIP DeepSeek с тем же ключом на том же endpoint вернул HTTP 200. Попытка получить ответ Kimi и вызвать инструмент через изолированный Hermes также завершилась ошибкой. Оставьте VIP DeepSeek основной моделью до восстановления маршрута Kimi.

Запрос с `DeepSeek-V4.1-Flash` без префикса `VIP-EVC-` вернул HTTP 500 с явным сообщением об отсутствии доступа к модели. Для `EVC-Com-model` и `VIP-DRCBS-model` проверена видимость в каталоге.

## Подключить профиль

Команды рассчитаны на установленный Hermes Agent **v1.0.0**. Для начала возьмите один профиль, например `developer`. На этом Mac его конфигурация находится в `~/.hermes/profiles/developer/config.yaml`. Для `orchestrator` путь будет `~/.hermes/profiles/orchestrator/config.yaml`. Ключ из сообщения следует перевыпустить и использовать новый.

```zsh
profile=developer
config_path="$(hermes -p "$profile" config path)"
env_path="$(hermes -p "$profile" config env-path)"
printf '%s\n' "$config_path" "$env_path"
```

Сохраните копию текущего `config.yaml` и откройте его в редакторе.

```zsh
(umask 077; cp "$config_path" "$config_path.before-alfagen.$(date +%Y%m%d-%H%M%S)")
nano "$config_path"
```

Объедините следующие настройки с существующим YAML. Добавьте `alfagen` внутрь текущего `providers`, если он уже есть. В секции `model` задайте `provider`, `default` и `streaming`. Если там остались `base_url`, `api_key` или `api_mode` от предыдущего маршрута, уберите их из этой секции. В секции `agent` задайте `reasoning_effort`, сохранив остальные настройки профиля.

```yaml
providers:
  alfagen:
    name: AlfaGen
    api: https://alfagen.moscow.alfaintra.net/evc-api
    key_env: ALFAGEN_API_KEY
    transport: chat_completions
    models:
      - VIP-EVC-DeepSeek-V4.1-Flash

model:
  provider: custom:alfagen
  default: VIP-EVC-DeepSeek-V4.1-Flash
  streaming: true

agent:
  reasoning_effort: low
```

Откройте локальный `.env` этого же профиля. Добавьте или обновите строку `ALFAGEN_API_KEY=<новый ключ>` в редакторе, сохранив остальные переменные. Так ключ остаётся в файле профиля с правами `0600` и не попадает в историю команд. [Провайдеры Hermes v1.0.0](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/website/docs/integrations/providers.md#named-custom-providers)

```zsh
(umask 077; touch "$env_path")
chmod 600 "$env_path"
nano "$env_path"
```

Если нужен повторный запрос каталога, скопируйте действующий ключ в скрытый ввод. В примере для macOS с `zsh` заголовок передаётся по stdin, в списке аргументов `curl` виден только `@-`. Для вывода ID используется `jq`.

```zsh
(
  setopt PIPE_FAIL
  read -rs 'alfagen_catalog_key?Ключ AlfaGen: '
  printf '\n' >&2
  printf 'Authorization: Bearer %s\n' "$alfagen_catalog_key" |
    curl --fail --silent --show-error --connect-timeout 10 --max-time 30 \
      --header @- 'https://alfagen.moscow.alfaintra.net/evc-api/models' |
    jq -r '.data[] | .id'
)
```

## Добавить AlfaGen в меню при новой установке

Добавьте этот блок в исходный [`profiles/analyst/config.yaml`](../profiles/analyst/config.yaml). Если в конфигурации роли уже есть `providers`, добавьте в неё только запись `alfagen`. Чтобы AlfaGen появился как дополнительный вариант, достаточно этой секции. Выбор основной модели задаётся отдельно через `model.provider` и `model.default`. [Провайдеры Hermes v1.0.0](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/website/docs/integrations/providers.md#named-custom-providers)

```yaml
providers:
  alfagen:
    name: AlfaGen
    api: https://alfagen.moscow.alfaintra.net/evc-api
    key_env: ALFAGEN_API_KEY
    transport: chat_completions
    discover_models: true
    models:
      - VIP-EVC-DeepSeek-V4.1-Flash
```

`discover_models: true` загружает список для текущего ключа из каталога AlfaGen. Запись в `models` позволяет сразу показать проверенный DeepSeek и использовать его, если каталог недоступен. Если в меню нужны только вручную выбранные ID, задайте `discover_models: false` и перечислите их в `models`. Модели из живого каталога могут быть недоступны для генерации, как показала проверка Kimi. [Настройка меню моделей Hermes v1.0.0](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/website/docs/user-guide/configuring-models.md)

У `analyst` файл `config.yaml` уже входит в `distribution_owned`. При подготовке новой поставки поднимите `version` в [`distribution.yaml`](../profiles/analyst/distribution.yaml) и проверьте исходники по [процедуре репозитория](../README.md#проверка-исходников-поставки).

```zsh
# Из корня репозитория, если analyst ещё не установлен
hermes profile install ./profiles/analyst --yes
nano "$(hermes -p analyst config env-path)"
```

В открытом `.env` добавьте `ALFAGEN_API_KEY=<действующий ключ>`. В новом чате выберите профиль `analyst`, откройте меню моделей и нажмите **Refresh Models** для обновления каталога. Для другой роли добавьте тот же блок в её исходный `config.yaml` и задайте ключ в её установленном профиле. Установка берёт конфигурацию из указанного источника. Обычное обновление сохраняет уже установленный `config.yaml`. [Установка и обновление поставок Hermes v1.0.0](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/website/docs/user-guide/profile-distributions.md)

## Проверить работу

Проверьте, что Hermes читает новый маршрут. Затем запустите свежую сессию из временного каталога и попросите прочитать синтетический файл. Ожидаемые признаки успеха в JSONL — события `tool_use` для `read_file`, `tool_result` с `is_error: false` и итоговое событие `result` с `exit_code: 0` и текстом `ALFAGEN_FILE_OK`.

```zsh
hermes -p "$profile" config get model.provider
hermes -p "$profile" config get model.default

probe_dir="$(mktemp -d)"
printf 'ALFAGEN_FILE_OK\n' > "$probe_dir/alfagen-check.txt"
hermes -p "$profile" chat --ignore-rules --oneshot --format stream-json \
  --in "$probe_dir" -t file \
  -q 'Прочитай alfagen-check.txt через read_file и верни точное содержимое.'
```

После успешной проверки повторите настройку `config.yaml` и `.env` для нужных ролей из `hermes profile list`, включая `orchestrator`, если он тоже должен работать через AlfaGen. Для Gateway и фоновых задач проверьте новую сессию или одну тестовую карточку в нужной роли. Если запущенный Gateway продолжает использовать прежнюю конфигурацию, перезапустите его штатным способом для вашей установки после завершения активных задач. Чтобы вернуть прежний маршрут, восстановите предыдущие значения из копии `config.yaml` и откройте новую сессию. Обычное обновление поставки сохраняет локальный `config.yaml`. [Сопровождение профилей](../hermes-profile-maintenance-guide.md)

AlfaGen принял явные `stream: true` и `stream: false`. Запрос без поля `stream` вернул HTTP 400 `Failed to read HTTP message`. Оставьте `model.streaming: true` для основного чата. В Hermes v1.0.0 прямая ветка без потока может отправить запрос без поля `stream`, поэтому при таком HTTP 400 во вспомогательной операции проверьте её маршрут отдельно. [Потоковый режим модели](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/website/docs/user-guide/configuration.md#disabling-api-streaming) · [Прямой вызов Chat Completions](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/agent/chat_completion_helpers.py#L769-L780)

### Подтверждение опасных команд

Вспомогательные вызовы Hermes идут в обход `model.streaming`. Сжатие контекста при активном хуке прогресса запрашивается потоково и работает, а проверка риска для `approvals.mode: smart` отправляется обычным запросом без поля `stream`. AlfaGen возвращает на него HTTP 400, проверка завершается `ESCALATE`, и Hermes спрашивает подтверждение на каждую команду. Признак в логах профиля:

```text
WARNING approval.gate: Smart approvals: LLM call failed after 0.0s (BadRequestError: Error code: 400 - ... 400 BAD_REQUEST "Failed to read HTTP message"), escalating
```

Объявите маршрут потоковым для вспомогательных вызовов в `config.yaml` профиля. Подстрока сравнивается с `base_url`, поэтому достаточно имени хоста:

```yaml
auxiliary:
  stream_only_base_urls:
    - alfaintra.net
```

После этого проверка риска получает ответ модели, безопасные команды выполняются без вопроса, а действительно опасные по-прежнему требуют решения. Установленный `config.yaml` обычное обновление поставки сохраняет, поэтому в рабочем профиле настройку задают отдельно:

```zsh
hermes -p "$profile" config set auxiliary.stream_only_base_urls '["alfaintra.net"]'
```

## Параметры из OpenCode

- **Глубина рассуждения.** Для первого запуска используйте проверенное `low`. Для разового переключения есть `hermes -p "$profile" chat --reasoning high`. Работу `high` на AlfaGen пока нужно подтвердить. В OpenCode варианты `xhigh` и `max` у вас отправляют `high`, а Hermes имеет собственные уровни для этих значений. [Обработка reasoning в Hermes v1.0.0](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/website/docs/integrations/providers.md)
- **Лимиты токенов.** Каталог AlfaGen не подтвердил значения контекста и вывода из OpenCode. Оставьте автоматическое определение Hermes до появления подтверждённого лимита для точного ID модели. [Настройка моделей в Hermes v1.0.0](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/website/docs/user-guide/configuration.md)
- **Тайм-ауты.** Начните со штатных значений Hermes. Если для этого профиля нужно задать 1200 секунд для запроса и 900 секунд ожидания активности, добавьте `request_timeout_seconds: 1200` и `stale_timeout_seconds: 900` в `providers.custom` рядом с `providers.alfagen`. Hermes v1.0.0 ищет эти настройки по эффективному ID `custom`, поэтому они распространяются на custom-маршруты этого профиля. Порог отсутствия активности отличается по смыслу от ожидания HTTP-заголовков в OpenCode. Чтение этих значений проверено локально. Фактическое ожидание на длинном запросе пока не проверялось. [Выбор тайм-аутов в Hermes v1.0.0](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/hermes_cli/timeouts.py#L13-L44) · [Настройки потока](https://github.com/NousResearch/hermes-agent/blob/v1.0.0/agent/chat_completion_helpers.py#L2815-L2834)
