# Терминал в профилях Hermes на macOS

11 декабря 2026 года. Проверено на рабочей копии `e792cfb` и установленном
Hermes Agent v1.0.0 (`2e0157dd93`, `/Users/alfa/.local/share/hermes-template-native/engine`).
Задача — выбрать место для общих правил работы с терминалом и привести их
к фактическому поведению macOS-хоста.

## Какой профиль действительно работает в терминале

`terminal` входит в набор `platform_toolsets.cli` только четырёх поставок.
Поэтому общий навык получили `developer`, `reviewer`, `tester` и
`profile-maintainer`.

| Профиль | `terminal` в поставке | Решение |
| --- | --- | --- |
| `developer` | да | навык `macos-terminal` |
| `reviewer` | да | навык `macos-terminal` |
| `tester` | да | навык `macos-terminal` |
| `profile-maintainer` | да | навык `macos-terminal` |
| `analyst`, `architect`, `planner`, `orchestrator` | нет (`file`, `skills`, `kanban`) | не подключать |
| `devops` | нет (`p1-delivery`, `skills`) | не подключать |

Проверка состава: `hermes -p <роль> tools list --platform cli` и
`platform_toolsets` в `profiles/<роль>/config.yaml`.

## Что подтвердилось на хосте

Инструмент исполняет команды через `/bin/bash -c` версии 3.2.57 (не через
`zsh` пользователя). Отсюда ограничения: нет `wait -n`, `mapfile`,
`declare -A`, `globstar`, `&>>`, `|&`; работают `set -o pipefail` и
`PIPESTATUS`. Границы времени — `TERMINAL_TIMEOUT=180` и foreground cap `600`
(`TERMINAL_MAX_FOREGROUND_TIMEOUT`); превышение cap переводит команду в
управляемый фон, а `rc=124` означает таймаут. `nohup`, `disown`, `setsid`,
`&` и запуск сервера в foreground отклоняются штатной проверкой.

Утилиты BSD: `sed -i ''`, `grep` без `-P`, `find` без `-printf` и с `-E` до
путей, `stat -f`, `date -r`, `shasum -a 256`. Есть `sort -V`, `xargs -P`,
`realpath`, `perl`, `caffeinate`, `lsof`; нет `timeout`, `setsid`, `flock`,
`gtimeout`, `ggrep`. `python3` из PATH — 3.9 из CommandLineTools. Homebrew —
`/opt/homebrew`, JDK — `/usr/libexec/java_home`. Файловая система
регистронезависима.

## Поставка

Источник — `shared/macos-terminal/SKILL.md`, копии кладёт
`scripts/sync-route-workflows.py --write` вместе с тремя прежними общими
навыками. Версии ролей подняты: `developer` 0.7.11, `reviewer` 0.6.8,
`tester` 0.6.10, `profile-maintainer` 0.1.12.

## Проверки

- `scripts/sync-route-workflows.py` без `--write` — копии совпадают.
- `scripts/check-profile-sources <SHA>` на снимке изменений: 9 манифестов,
  копии общих навыков и 39 модульных тестов пройдены. Для прогона взят
  `HERMES_VERSION` установленного хоста (1.0.0): манифесты требуют `>=0.23.7`,
  а закреплённая в скрипте версия 0.23.6 отклоняет их ещё до этой правки.
- Репетиция в отдельном `HERMES_HOME`: `hermes profile install` и
  `hermes profile update` ставят `macos-terminal`, навык виден в
  `hermes -p tester skills list --enabled-only`, установленная копия совпадает
  с источником.

Рабочий Hermes обновлён по отдельному поручению владельца: `hermes profile
update` выполнен для `developer`, `reviewer`, `tester` и
`profile-maintainer`. `profile info` показывает новые версии и прежний
`Source`, локальные `config.yaml` сохранены, а установленные копии
`macos-terminal` побайтно совпадают с источником. Навык виден в
`hermes -p <роль> skills list --enabled-only` во всех четырёх профилях.
Изменения подхватывает новый чат роли.

Правка собственной поставки `profile-maintainer` применена вместе с
остальными по прямому поручению владельца; отдельное независимое ревью
этой ревизии ещё не проводилось.

