# Рабочий процесс и протокол переходов между ролями

Этот документ задаёт оболочечно-независимый маршрут работы команды от поручения владельца (включая Волну 0 нового проекта) до сдачи проверенного результата, а также замки против ревью-пинг-понга и стагнации. Конкретные вызовы инструментов трекера/доски для твоей оболочки описаны в активном адаптере из `docs/project.md`.

Имена шаблонов и файлов адаптера ниже относятся к исходному протоколу.
Рабочий цикл этого репозитория описан в [спецификации Hermes Dev Profiles](docks/hermes-dev-profiles-implementation-spec.md#4-workflow-на-одной-доске-hermes-kanban).

## 1. Наглядная схема процесса

```mermaid
flowchart TD
    Owner["Владелец (Бриф / Поручение)"] --> Planner["Planner: проверка docs/project.md в HEAD и план"]
    Planner -->|"Волна 0: нет паспорта / заглушки <...> / не в HEAD"| Wave0["Analyst (Волна 0): Clean-Shell Probe + дымовой прогон + коммит паспорта"]
    Wave0 -->|"Не хватает системной утилиты / версии"| Arb0["ESCALATE_BLOCKER(needs_input) Владельцу"]
    Wave0 -->|"SUBMIT_FOR_REVIEW"| Rev0["Reviewer: приёмка паспорта и .gitignore в HEAD"]
    Rev0 -->|"APPROVE_CANDIDATE (parent готов)"| Planner_Ready["Декомпозиция этапов (на готовом HEAD)"]
    Planner -->|"Паспорт уже подтверждён в HEAD"| Planner_Ready
    Planner_Ready -->|"Разведка фактов / телеметрии"| Analyst["Analyst: обследование и метрики"]
    Planner_Ready -->|"Технический выбор и контракты"| Architect["Architect: контракты, Pre-Mortem и ADR"]
    Planner_Ready -->|"Новое поведение без критериев"| QA_Pre["QA (Режим А): критерии + BVA + teardown"]
    Analyst -->|"COMPLETE_TASK"| Planner_Ready
    Architect -->|"SUBMIT_FOR_REVIEW / COMPLETE_TASK"| Planner_Ready
    QA_Pre -->|"SUBMIT_FOR_REVIEW"| Rev_Pre["Reviewer: ревью критериев"]
    Rev_Pre -->|"APPROVE_CANDIDATE (parent готов)"| Dev["Developer: Gate 0 + чек + реализация + teardown"]
    Planner_Ready -->|"Известный сценарий"| Dev
    Dev -->|"SUBMIT_FOR_REVIEW"| Rev["Reviewer: 1 проход по 3 линзам + Security (замок методики)"]
    Rev -->|"Раунд 1-2: REQUEST_CHANGES"| Dev
    Rev -->|"Раунд 3 (спор): REQUEST_CHANGES → оформи DISPUTE.md"| Dev
    Dev -->|"Стоп-кран (2× спор / Раунд 3)"| Arb["Исполнитель вызывает ESCALATE_BLOCKER(needs_input)"]
    Rev -->|"APPROVE_CANDIDATE (при отдельном QA)"| QA_Post["QA (Режим Б): независимое испытание"]
    QA_Post -->|"COMPLETE_TASK (CANDIDATE_PASS / FAIL)"| Planner_Check["Planner: контроль этапа / выпуска"]
    Rev -->|"APPROVE_CANDIDATE (без отдельного QA)"| Planner_Check
    Planner_Check -->|"При CANDIDATE_FAIL: новая задача фикса"| Dev
    Planner_Check -->|"COMPLETE_TASK: все критерии закрыты"| Owner_Done["Владелец (Принятый результат)"]
```

## 2. Абстрактный протокол переходов (единый для всех оболочек)

Ядро харнесса использует **6 абстрактных переходов** (имена ниже — протокольные глаголы; точные имена инструментов и ключи параметров всегда берутся из активного адаптера оболочки `harness/shells/<оболочка>/<адаптер>.md`):

- **`DISPATCH_TASK(assignee, body, workspace_mode, parents)`** — создать/назначить задачу роли с явной рабочей копией и зависимостями.
- **`SUBMIT_FOR_REVIEW(reviewer, summary)`** — передать результат на независимую проверку, явно указав `reviewer`, а `code_commit`, `evidence_commit` и путь к отчёту — в 1-й строке `summary ≤ 500` знаков.
- **`REQUEST_CHANGES(reason)`** — вернуть работу исполнителю; в `reason ≤ 500` знаков указать номер раунда, открытые ID `R1-xx` и путь/канал полного разбора с замороженными условиями закрытия.
- **`APPROVE_CANDIDATE(verified_ref, summary)`** — положительная приёмка кандидата исключительно со стороны `Reviewer` с проверенной подписью ревизии.
- **`COMPLETE_TASK(summary, metadata)`** — нейтральное завершение не-ревьюерской задачи: сдача этапа (`Planner`), независимое испытание (`QA` Режим Б с `CANDIDATE_PASS`/`CANDIDATE_FAIL`) или самостоятельная задача `Analyst`/`Architect` без назначенного ревью.
- **`ESCALATE_BLOCKER(kind: needs_input | capability, reason)`** — остановить задачу на решение владельца или подтверждённый внешний блокер *(вызывает **строго исполнитель**, но не `Reviewer`)*.

## 3. Таблица переходов («Кто → Кому → Что передать → Переход»)

| Условие (Ситуация) | Кто → Кому | Что обязательно передать на выходе | Протокольный переход |
| :--- | :--- | :--- | :--- |
| **Волна 0 (`Bootstrap Gate`):** нет `docs/project.md`, есть `<...>` или паспорт и `.gitignore` не в `HEAD` | `Planner → Analyst → Reviewer` | Подтверждённый `docs/project.md` (с «Активными паками»), `FINDINGS-ENV.md` и `.gitignore` в `HEAD` | `DISPATCH_TASK(Analyst, dir)` → `SUBMIT_FOR_REVIEW(Reviewer)` (`parent` для кода) |
| На Волне 0 нет обязательной утилиты / версии | `Analyst → Владелец` | Срез остального окружения + **готовая команда установки в 1 строку** (без `sudo`/`apt`/`winget`/`brew`) | `ESCALATE_BLOCKER(kind="needs_input", reason="Missing tool/version: ...")` |
| Нужна разведка кода, версий или метрик | `Planner → Analyst` | Вопрос, разрешённые пути и критерий полноты | `DISPATCH_TASK(Analyst)` → `COMPLETE_TASK` *(или `SUBMIT_FOR_REVIEW` при ревью)* |
| Нужен архитектурный выбор, FSM и контракты | `Planner → Architect` | Сценарий, факты `Analyst`, `Pre-Mortem` и `teardown` в ADR | `DISPATCH_TASK(Architect, parents=[...])` |
| Новая функция без операциональных критериев | `Planner → QA` | Бриф, область поведения, `TIER_1`, BVA и `teardown` | `DISPATCH_TASK(QA)` (`parent` для `Developer`) |
| Критерии или ADR готовы к утверждению | `QA / Architect → Reviewer` | Путь и SHA, дословная команда, свидетель, `teardown`, негативный контроль | `SUBMIT_FOR_REVIEW(reviewer=<reviewer>, summary=...)` *(либо `COMPLETE_TASK` без ревью)* |
| Паспорт в `HEAD` и критерии готовы | `Planner → Developer` | 5 разделов, `workspace_path`, ссылки на критерии/ADR, `Out-of-Scope` | `DISPATCH_TASK(Developer, parents=[...])` |
| Код готов, проверены `callers` и `teardown` | `Developer → Reviewer` | `code_commit` (+ `evidence_commit`), путь к `HANDOFF.md` в 1-й строке `summary ≤ 500` зн. | `SUBMIT_FOR_REVIEW(reviewer=<reviewer>, summary=...)` |
| Найдены `BLOCKER` / `MAJOR` (Раунд 1–2) | `Reviewer → Исполнитель` | Полный разбор по `REVIEW.template.md` + `reason ≤ 500` зн. с ID и условием закрытия | `REQUEST_CHANGES(reason=...)` |
| Независимое испытание (`Режим Б QA`) | `Developer (done) → QA → Planner` | Проверенный `code_commit`; вердикт `CANDIDATE_PASS`/`CANDIDATE_FAIL` и `HANDOFF.md` | `COMPLETE_TASK(summary="CANDIDATE_PASS \| CANDIDATE_FAIL на code_commit=<SHA>: ...", metadata={"verdict": "...", "verified_ref": "<SHA>"})` |
| **Стоп-кран** (2 возврата спора по ID, 3-й возврат / Раунд 3, `read-only` блокер или конфликт `SPEC.md`) | `Исполнитель (не Reviewer!) → Владелец / Planner` | Сводка в `docs/tasks/<ID>/DISPUTE.md` (`DISPUTE.template.md`) или `HANDOFF.md` | `ESCALATE_BLOCKER(kind="needs_input" \| "capability", reason="...")` |
| Все обязательные критерии подтверждены | `Reviewer → Planner` | Вердикт `PASS`, проверенный `code_commit` в 1-й строке `summary` | `APPROVE_CANDIDATE(verified_ref=<code_commit>, summary=...)` |
| Все этапы поручения закрыты | `Planner → Владелец` | Итог, версия/артефакт, сводка проверок и команда запуска | `COMPLETE_TASK(summary=...)` |

## 4. Выбор маршрута, шлюз Волны 0 и двойной замок против пинг-понга

- **Шлюз Волны 0 (`Bootstrap Gate`):** если `docs/project.md` отсутствует, содержит `<...>`, не подтверждён чистой пробой неинтерактивного `PATH` или не закоммичен в `HEAD` вместе с `.worktrees/` и `artifacts/` в `.gitignore` — начинай с Волны 0 (`Analyst → Reviewer`), ставя её в `parents` задачам разработки.
- **Короткая задача с готовым операциональным критерием:** 1 задача `Developer` со штатным ревью `Reviewer` (нулевой налог бюрократии на простых правках).
- **Новая функция или критерий с замерами времени/ресурсов/состояния процесса:** сначала операционализация критериев `QA → Reviewer` (со свидетелем `TIER_1` и `teardown`), затем `Developer`.
- **Двойной замок против пинг-понга `Developer ↔ Reviewer` (единый порог Раунда 3) и пустое окно Раунда 2+:**
  1. **Пустое окно на Раунде 2+ и `[truncated`:** каждый новый запуск сессии начинает с пустого контекста — прочитай `harness/roles/<роль>.md`, `docs/project.md`, свежий разбор из `reviews/` / `./artifacts/reviews/` и актуальные `SKILL.md` заново, не полагаясь на прошлые `[x]`; при маркере `[truncated` в тексте карточки дочитай полную карточку штатной командой адаптера.
  2. **Замок методики после Раунда 1:** в Раунде 1 `Reviewer` фиксирует закрытый список замечаний и **точное условие закрытия** каждого `BLOCKER`/`MAJOR`. В Раундах `2+` проверяется строго дельта по зафиксированному условию, без смены методики и без новых замечаний к неизменённому коду.
  3. **Единый стоп-кран на границе Раунда 3:** если один и тот же ID отклонён 2 раунда подряд из-за спора о способе проверки **или** задача получила 3-й возврат (Раунд 3 без сходимости) — исполнитель оформляет `docs/tasks/<ID>/DISPUTE.md` и вызывает `ESCALATE_BLOCKER(kind="needs_input", reason="Stop ping-pong: ...")`.

## 5. Единый контракт постановки задачи (5 разделов)

Каждое поручение оформляется по `docs/templates/TASK-CARD.md`: `## Задача`, `## Входные данные`, `## Результат`, `## Ограничения и Out-of-Scope`, `## Критерии приёмки`. Каждый критерий с таймингом, процессами, паузами или ресурсами задаёт дословную команду, внешнего свидетеля `TIER_1`, численный порог и условие штатного завершения (`teardown` `exit_code = 0`).

## 6. Протокол вопроса владельцу и эскалации

*(Принцип: «Примитив на MRE → Смена класса механизма → Развилка».)* Выходи к владельцу при смене цели/объёма/критериев/среды, запросе прав или пакетов ОС, доказанном отказе неизменяемого внешнего примитива на MRE, архитектурной развилке (смена `SPEC.md`), публикации или стоп-кране ревью (Раунд 3 / 2 возврата спора по одному ID).

1. **Проверь, что ответа ещё нет:** сверь задачу, `docs/project.md`, `SPEC.md` и `ADR`.
2. **Двойной замок до эскалации (и завершение независимой части):**
   - на Волне 0 обследуй все остальные утилиты;
   - проверь **голый примитив на 1-процессном MRE** (`TIER_1`) и **другой класс механизма** по документации (`proving-possible`). Если примитив работает — баг в твоём коде (эскалация не допускается); если нет и альтернатива меняет `SPEC.md` — **заверши всю независимую часть карточки** до эскалации;
   - **граница `read-only` цели и продуктовый инвариант:** для `read-only` целевого репозитория отличайте штатные артефакты сборки/кеша (создаваемые его сборщиком/тестом) от несанкционированной записи инструментов/расширений в его исходники; до `ESCALATE_BLOCKER` или сужения критерия убедись, что конечный продуктовый инвариант пользователя сохранён.
3. **Запиши двухуровневый запрос:** *Суть решения (1–2 фразы + команда установки пакета, если нужен)* → *Доказанный MRE* → *Варианты А / Б с последствиями* → *Рекомендация* → *Первый шаг после ответа* + ссылка на `HANDOFF.md` / `THINKLOG.md`.
4. **Останови задачу видимым статусом (только исполнитель):** вызови `ESCALATE_BLOCKER(kind="needs_input" | "capability", reason="...")` *(комментарий с вопросом человеку пиши по правилам адаптера только перед `needs_input`, не при обычном закрытии)*. Закрывать задачу с открытым блокером как `PASS` нельзя.
5. **Разбор и возобновление:** для разбора эскалации человеком или советником используй `ESCALATION-TRIAGE.template.md`; после ответа зафиксируй решение в `docs/project.md` / `SPEC.md` / `ADR` / `HANDOFF.md` и продолжай с ожидавшего шага.

## 7. Зоны ответственности по документам проекта

> `AGENTS.md`, `harness/**`, `docs/templates/**`, исходный бриф (`docs/PROMPT.md`), персоны, скиллы и конфиги оболочек — только для чтения (`read-only`).

| Документ и шаблон | Ответственная роль | Когда обновляется |
| :--- | :--- | :--- |
| `README.md` (`README.template.md`) | `Developer` (проверяет `QA` / `Reviewer`) | При изменении установки, первого запуска или проверки человеком (`quality/project-docs.md`) |
| `docs/project.md` (`project.template.md`) + `.gitignore` | `Analyst` (Волна 0 под ревью `Reviewer`), Владелец или `Planner` | На Волне 0 до создания изолированных веток и при изменении проверенных команд, `PATH`, активных паков или ролей *(правка §6 в задаче кода включается внутрь `code_commit`!)* |
| `docs/pitfalls-inbox.md` (`pitfalls-inbox.template.md`) | Любая роль (автономный черновик) → Владелец (промоушн) | При обнаружении новой особенности/ограничения проекта без паузы работы; подтверждённые записи человек переносит в `docs/pitfalls.md` или `docs/project.md` §6 |
| `docs/specs/<тема>/SPEC.md` (`SPEC.template.md`) | `Planner` / `QA` | Для общих требований и операциональных критериев |
| `docs/decisions/ADR-NNN-*.md` (`ADR.template.md`) | `Architect` | При значимом техническом выборе или отклонении |
| `docs/checklists/acceptance.md` (`ACCEPTANCE.template.md`) | `QA` или `Developer` | Для повторяемой приёмки функциональности или выпуска |
| `docs/compatibility.md` | `QA` (сверяет `Reviewer`) | После фактического прогона на конкретной матрице версий |
| `docs/runbooks/*.md` (`RUNBOOK.template.md`) | `Developer` или `QA` | При воспроизведённом сбое среды и проверенном восстановлении |
| `docs/tools.md` *(опционально)* | `Analyst` / `Developer` | При проверке сервиса, MCP или локального инструмента (без секретов) |
| `docs/tasks/<TASK_ID>/` (`TASK.md`, `HANDOFF.md`, `THINKLOG.md`, `DISPUTE.md`, `FINDINGS-ENV.md`) и разборы ревью | Соответствующая роль по `handoff.md` | Шаблоны `TASK-CARD.md`, `HANDOFF.template.md`, `THINKLOG.template.md`, `DISPUTE.template.md`, `REVIEW.template.md` |
