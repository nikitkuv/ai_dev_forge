# AI Development Forge — Runbook

## Локальные операции без вызова модели

Восстановление начинайте с `python .ai/tools/forge.py context`: прочитайте metadata, затем Backlog и текущие evidence. `section` извлекает разделы, `fingerprint` хеширует scope, `validate --project --adapters` проверяет структуру, drift и конформанс (включая отчёт `rule_drift` и расхождения router-блока с `.ai/custom/rules.yaml`). `rules` — read-only отчёт о дрейпе правил без вызова модели: violations с путями либо `judgment` для норм без pattern. `evidence-check <TASK-path>` возвращает вердикты review-freshness/testing/fast-assurance; `evidence-check --epic <EPIC-ID>` — готовность Epic gate. `next-id --kind <task|bug|inv|epic|adr|mut>` выделяет идентификаторы.

Поиск: `query "<термины>" [--kind ...] [--area ...] [--since YYYY-MM]` — ранжированные указатели по durable-записям, включая `execution/completed/` и архив Backlog. Индекс `.ai/local/index.db` пересобирается автоматически и не является evidence.

Для sync используйте `adapters --diff` и утверждённый preview token. Для проверок — `checks <packet.json> --execute`. `role --assignment-file` подставляет нейтральный контракт и выполняет bounded preflight. Нельзя автоматически сменить provider после ошибки.

Статусные правки идут через helpers: `transition task|epic`, `epic-start`, `epic-complete`, `accept-record`, `backlog add-bug|update-row|archive-row|archive-all`, `inv-create`, `commit-scoped`. При отклонённой или исправленной сдаче `accept-record --follow-up-root-cause <cause> --follow-up-fix-target <target> --follow-up-rationale <why>` записывает `Process Follow-up` в той же транзакции; без фактов переход в `DONE` для такой сдачи отклоняется. Мутирующие команды показывают preview и применяются по `--apply TOKEN` с journal-откатом. Терминальные переходы переносят строку в `BACKLOG-ARCHIVE.md` той же транзакцией. `backlog stale-rows --older-than <N>` — read-only отчёт об устаревших строках. Форматы команд: [.ai/tools/USAGE.md](.ai/tools/USAGE.md).

При bounded Task Start grant выполните `task-start-check <TASK-path>`. Приёмка и Git gates остаются отдельными.

## Таймауты

По умолчанию Forge даёт 6 часов на каждую команду в новом пакете проверок и 6 часов на один вызов внешней роли. Для более долгой работы агент может сам увеличить время, например задать `--timeout 43200` в `checks-new` или `role`. Для старых Node-лаунчеров используется `FORGE_ROLE_TIMEOUT_MS` в миллисекундах. Ограничения платформы, пользователя, проекта и самих тестов сохраняются.

Если инструмент вернул управление, проверьте, работает ли процесс. Живой процесс нужно дождаться в той же сессии. Если Forge остановил проверку, в отчёте будет `failure: "timeout"`, а рядом — лимит `timeout_seconds`, длительность `duration_seconds` и путь к логу. Перед повтором проверьте побочные эффекты. Агент может самостоятельно увеличить свой лимит и повторить только прерванную безопасную проверку, сохранив оба результата.

Старые JSON-пакеты сохраняют прежние значения. Перед запуском замените устаревшие ограничения, которые назначил сам агент, или создайте новый пакет через `checks-new` без `--timeout`. [Примеры команд](.ai/tools/USAGE.md#writing-check-packets).

## Режим выполнения planner и reviewer

`.ai/project.yaml` хранит `role_execution.mode`: `claude_with_codex` (Claude Code + Codex CLI через `codex exec`), `codex_with_claude` (Codex + Claude Code 2.1.203+), `native_subagents` (внутренние агенты платформы). Для OpenCode-led setup при отсутствии route предлагается `native_subagents`; запись только после approval. Обе роли получают полный neutral contract и тот же Epic assignment или Review Packet.

Выбранный внешний route не имеет fallback: preflight failure, несовпадение оркестратора, timeout, malformed result блокирует стадию. Для переключения измените `role_execution.mode` с подтверждением и выполните adapter sync.

Для `claude_with_codex` используйте managed launcher:

```text
node .claude/forge/codex-role-runner.mjs --preflight
node .claude/forge/codex-role-runner.mjs --role <epic-planner|reviewer> --prompt-file <temporary-file>
```

Launcher ищет Codex: `FORGE_CODEX_BIN`, `%APPDATA%\npm\`, каталог `node.exe`, затем PATH. Каждый кандидат проверяется через `codex --version`, `codex exec --help`, `codex login status`. Prompt передаётся через stdin в `codex exec --ephemeral --sandbox read-only`. Из child environment удаляются `BASH_ENV`, `CLAUDE_PLUGIN_DATA`, `CODEX_COMPANION_*`. Разрешённые исправления: установить `@openai/codex`, `codex login`, перезапустить Claude Code или задать `FORGE_CODEX_BIN`.

## Вызов skills

| Действие | Codex CLI | Claude Code |
| --- | --- | --- |
| Явный skill | `$forge-skill-name` | `/forge-skill-name` |
| Root router | `AGENTS.md` | `CLAUDE.md` |

Обычный запрос допустим, но обязательный lifecycle маршрутизируется через Forge skill.

## 1. Новый проект

1. Скопируйте `.ai/` в корень проекта.
2. Отправьте:

```text
Read .ai/BOOTSTRAP.md and initialize this repository as a new project.
Create Codex, Claude Code, and OpenCode adapters.
Communicate with me in Russian and start the product interview.
```

3. Утверждайте SPEC, архитектуру/ADR, Backlog, Epic plan, optional Epic Start, adapters и final validation отдельно.
4. После bootstrap первая TASK остаётся `TODO`.

Skill: `forge-bootstrap-new`.

## 2. Существующий проект

```text
Read .ai/BOOTSTRAP.md and initialize this existing repository.
Analyze the current code and documentation before starting the interview.
Create Codex, Claude Code, and OpenCode adapters.
Communicate with me in Russian.
```

Агент собирает evidence из кода, тестов, документов и Git, показывает конфликты до создания canonical target state. Найденные проблемы попадают в Backlog после решения пользователя.

Skill: `forge-bootstrap-existing`.

## 3. Продолжение разработки

```text
Read the project router, recover development state from canonical files and Git, and report the current gate.
```

Skill `forge-resume-development` определяет ordered `execution/planned/` queue, active/paused Epic, TASK statuses, текущий gate, актуальность fingerprints и незавершённый Git diff. Если результат не сохранён в TASK или plan, этап выполняется повторно. `query` помогает найти прошлый контекст по ADR/INV/INT/TASK.

## 3A. Локальные интеграции

Чистый Forge не имеет `.ai/integrations/`. Проект добавляет definition по `.ai/templates/integration.yaml` и настраивает MCP/API/CLI отдельно. Definition содержит profile, operations, scope, access policy, consumers и bindings, но не credentials. Вызов — только явно выбранным совместимым skill.

Для доски задач используется `work_source` и `forge-intake-external-work`. Product-change кандидаты фиксируются intent-записью (`origin: external-work`) до canonical-изменений; отвергнутые остаются `rejected` INT. Связи с Epic/Bug/Task записываются после approval; доска не становится lifecycle authority. Примеры: [docs/local-integrations.md](docs/local-integrations.md).

## 4. Новая feature или идея

```text
Добавь новую фичу: <описание>.
```

Skill `forge-intake-feature`:

1. резервирует `INT-NNNN` и пишет черновик `intents/INT-NNNN-<name>.md`;
2. дозаполняет шаблон через интервью и показывает запись на подтверждение;
3. уточняет target behavior;
4. создаёт `PLANNED/OUTLINE` Epic со ссылкой на INT;
5. показывает SPEC diff и при необходимости ARCHITECTURE/ADR diff;
6. переводит Epic в `READY` после утверждения requirements, boundaries и dependencies;
7. не изменяет active work без Replan.

Отвергнутая или отложенная идея остаётся INT-записью (`outcome: rejected`/`deferred`) без Epic.

## 5. Новый баг

```text
Зафиксируй баг: <ожидаемое и фактическое поведение>.
```

Skill `forge-intake-bug` определяет происхождение: баг в непринятой TASK возвращает ту же TASK в `IN PROGRESS`; баг в принятом коде получает `BUG-*` со status `OPEN`. Пользователь выбирает severity/priority и способ планирования. Терминальное разрешение архивирует строку той же транзакцией.

## 6. Переприоритизация

Skill `forge-reprioritize-backlog` строит dependency graph и сравнивает его с пользовательским порядком. Конфликтующий порядок объясняется и меняется только после подтверждения. `backlog stale-rows --older-than <N>` подсвечивает кандидатов на отмену; закрытие остаётся явным решением. Легаси-терминальные строки переносятся `backlog archive-all` или `archive-row --id <ID>`.

## 7. Подготовка Epic

Skill `forge-prepare-epic` для Plan Approval требует status `PLANNED`, readiness `READY`, approved requirements и boundaries, явные dependencies/blockers, отсутствие другого workspace для того же Epic. Unsatisfied dependencies блокируют Epic Start, но не подготовку очереди. Подготовка проходит ступенчатым интервью: цель и ожидаемый результат → дизайн интерфейса (`Interface Delta`) → риски и критические пути → скелет декомпозиции. Каждая ступень подтверждается пользователем до следующей, отвергнутая дорабатывается и подтверждается заново, а объединение ступеней допустимо только для bounded эпиков с записанной rationale. После подтверждения скелета оркестратор вызывает `epic-planner` для деталей (test cases, change maps, fuzz plans, delivery-track evidence), проверяет предложение и показывает plan и TASK definitions. Plan Approval сверяет план с подтверждённым интервью: несогласованное изменение интерфейса или scope возвращает план на ступени. TASK с изменениями public interfaces получает `Contract Sketch` — утверждённую форму контракта или явное none; изменение формы относительно sketch требует Replan. Уже утверждённые планы in-flight эпиков продолжают работу без повторного интервью, TASK без sketch не блокируются. После Plan Approval создаётся `execution/planned/EPIC-*`; Backlog status остаётся `PLANNED`. Epic Start отдельно проверяет зависимости и перемещает workspace в `execution/active/`.

## 8. Запуск и выполнение TASK

Task Start всегда явный. Перед подтверждением покажите goal, scope, acceptance criteria, affected surface, risk flags, Contract Sketch, Verification Plan, review focus и delivery track с rationale. Утверждённый Contract Sketch связывается как boundary constraint; изменение формы контракта уходит в Replan до принятия нового кода.

```text
Task Start
→ implementer
├─ fast → orchestrator assurance
└─ standard → strong reviewer → tester
→ AWAITING USER ACCEPTANCE
```

Delivery track — отдельная ось от model tier и `risk level`. `fast` разрешён только для ограниченной, обратимой, однозначной TASK с детерминированной проверкой. Public contract, auth/security/privacy, persistence/data format/schema/migration, concurrency/shared core, dependency/build/package/deploy/runtime infrastructure, внешняя интеграция, critical path, ослабление тестов или неопределённость требуют `standard`. Оба track используют implementer и TDD.

На fast track оркестратор без reviewer и tester проверяет scope, fingerprint, test integrity и повторяет approved focused checks. Standard track использует Review Packet, strong reviewer и tester. Reviewer выполняет adversarial review production surface; дефекты тестов и dev-only artifacts — advisory observations. Tester запускает:

1. новые/изменённые тесты;
2. affected-component tests;
3. bounded `Task fuzz smoke` при итоговом fuzzing impact;
4. scoped lint, typecheck, build и profile-specific checks.

Полный project test suite и unscoped project-wide checks не являются Task gate. После production-исправления заново выполняются strong review и testing; после supporting-only — только selected testing.

## 9. Ручная проверка и Task Acceptance

Пока пользователь тестирует, TASK остаётся `AWAITING USER ACCEPTANCE`. Возможные ответы: принять TASK, запросить исправления, продолжить проверку. Skill `forge-complete-task` переводит TASK в `DONE` после явного Task Acceptance. Task Acceptance и следующий Task Start — разные gates.

## 10. Replan

Изменение scope, порядка или состава TASK активного Epic требует причины, точного diff plan/TASK, подтверждения пользователя. Опечатки и исправления ссылок Replan не требуют. Изменение формы контракта относительно утверждённого `Contract Sketch` также требует Replan до принятия нового кода. Новая или изменённая TASK требует собственного Task Start.

## 11. Завершение Epic, validation и fuzzing

Skill `forge-complete-epic` переводит Epic в `VALIDATING` и вызывает `epic-validator` для exact aggregate fingerprint: полный regression suite, project-wide lint/typecheck/build, integration/E2E, critical paths и quality-profile gates.

Результаты Epic Validation: `PASSED` → `FUZZING`; `PASSED WITH ACCEPTED EXCEPTIONS` → `FUZZING` после принятия рисков; `FAILED` → `ACTIVE` и Replan; `BLOCKED` → `ACTIVE` и решение по отсутствующей capability.

После passing Epic Validation выполняется fuzzing gate. При approved `not applicable` оркестратор не вызывает fuzzer, если все итоговые Task impacts `none`, surface совпадает с планом, alternative risk coverage прошёл и fingerprint актуален; иначе вызывается read-only fuzzer. Результаты: `PASSED`, `NOT APPLICABLE`, `HARNESS REQUIRED`, `FINDINGS`. После изменений повторяются review, testing, Epic Validation и fuzzing. Epic Acceptance завершает Epic; следующий queued Epic не запускается автоматически.

## Автономное выполнение и наблюдение

После завершения всех шести этапов Bootstrap можно сказать «Подготовь автономный запуск с текущей задачи», «Приостанови прогон» или «После эпика передай работу мне». Навык `forge-autonomy` использует общие для всех платформ команды. Для черновика выполните `python .ai/tools/forge.py autonomy draft --provider codex --decision-ref decision-007 --output ../delivery.json`. Проверьте перечень `needs_review` и заполните недостающие данные. Черновик не запускает модели.

В политике `scope: continuous` выбирает доступные эпики по Backlog. Разрешение `planning` охватывает подготовку одного эпика, а `backlog` задаёт общие пределы для новых неподготовленных эпиков. `on_empty: wait` оставляет процесс ждать добавления строк в Backlog текущей копии без вызовов модели.

Для подготовленного эпика или пакета эпиков доступен [запуск по явно согласованной политике](.ai/tools/USAGE.md#autonomous-delivery). Сначала проверьте `python .ai/tools/forge.py autonomy preview --policy ../delivery.yaml`. Команда `autonomy run` запускает отдельные процессы ролей и проверок в локальной копии. Для управления из другого терминала в исходном проекте используйте `autonomy status`, `pause`, `resume` и `stop`. Лимит провайдера завершает прогон. После остановки результат находится по пути `observation.checkout`. Автоматического переноса правок в исходный проект нет.

После интерактивного Bootstrap в Git-проекте можно проверить, какой следующий шаг предложит Forge. Команда `python .ai/tools/forge.py autonomy preview` ничего не записывает. [Инструкция к пилоту](.ai/tools/USAGE.md#autonomy-shadow-pilot) описывает наблюдение, историю попыток и остановку. Пользователь продолжает обычную работу и отдельно принимает задачи. [Архитектура автономного режима](docs/autonomous-mode.md) описывает также запланированные возможности.

## 12. Pause и resume

Приостановка требует подтверждения: Epic/TASK получают `PAUSED`, каталог перемещается согласованно с Backlog. Продолжение — через `forge-resume-development` с явным разрешением.

## 13. Security audit

`forge-security-audit` запускается явным запросом с точным scope. По умолчанию strong security auditor local, read-only, без установки инструментов, network и production/external scanning. Findings превращаются в Bug, TASK или Epic по решению пользователя.

## 13A. Ad hoc investigation

```text
Исследуй, почему алгоритм расчёта работает медленно.
```

`forge-investigate` создаёт `investigations/INV-NNNN-<name>.md`, передаёт анализ агенту `investigator` и выполняет согласованные эксперименты. «Исследуй и исправь» разрешает прямое исправление в пределах проблемы. Outcomes:

- `no_action` — сохранить выводы;
- `promoted` — оформить Bug, Epic или Replan через существующий approval;
- `fixed_directly` — исправить и проверить без TASK workflow;
- `unresolved` — сохранить гипотезы и следующие эксперименты.

При `fixed_directly` INV перечисляет added, modified и removed paths, verification commands/results и fingerprint. Commit не выполняется автоматически. При promotion Epic planner проверяет baseline и использует актуальные выводы через `research_refs`.

## 13B. Standalone mutation testing

Сначала Forge предлагает файлы для мутаций, тесты, общие зависимости и исключения с обоснованием выбора. Пользователь видит порядок партий, команды и версию инструмента, цель, лимиты времени и анализа. После обсуждения Forge сохраняет ссылку на решение и хеш плана в записи кампании. Перед baseline команда `forge.py mutation-plan <путь-к-MTC.yaml> --check-approval` сверяет план с решением. Согласованные партии продолжаются в пределах бюджета. Изменение плана возвращает его на обсуждение.

При `audit_first` Forge собирает результаты партий и предлагает исправления по наблюдаемому поведению. При `batch_then_fix` он возвращается к той же партии после одобренного исправления. Для закрытия исправленной находки нужны обычные тесты на исходном коде, свежий прогон всей затронутой партии и сопоставление поведения со старой находкой. Ссылка из завершённой задачи указывает, какую кампанию продолжать.

Mutation testing не зависит от Task/Epic lifecycle:

```text
Проведи mutation testing для src/billing с тестами tests/billing.
```

Skill `forge-mutation-test` требует exact scope, fingerprint, команды и budget. Bare-запуск — fast `mutation-runner`: baseline, mutation backend, normalized metrics и запись `quality/mutation-testing/runs/MUT-NNNN.yaml`. Forge не устанавливает backend; отсутствие настройки даёт `SETUP REQUIRED`. Strong `mutation-analyzer` — только по явному разрешению при наличии candidates:

```text
Проведи mutation testing для src/billing и проанализируй выжившие мутанты, максимум 20 candidates.
```

Отложенный анализ того же `MUT-0007` не повторяет campaign. Mutation run не меняет Backlog, Epic/TASK status, gates или development evidence.

До согласования плана составьте `selection.test_mapping` для каждого пути. Проверьте вызывающий код, интеграционные тесты и фильтры CI. Сверьте фактически собранные тесты и путь импортированного модуля с планом. Для нескольких партий, дорогого запуска или неизвестной стоимости сначала выполните небольшую первую партию. Зафиксируйте в `pilot_review` причины сбоев, прогноз времени и решение. Перед каждой партией запускайте `mutation-plan <путь-к-кампании> --check-approval --batch B001`, подставляя её ID.

Если Cosmic Ray не выдаёт данные о покрытии, в секции `results` укажите

```yaml
no_coverage: null
no_coverage_reason: "Cosmic Ray не измерял выполнение мутированных строк"
```

Для расчёта используйте `python .ai/tools/forge.py mutation-metrics quality/mutation-testing/runs/MUT-0007.yaml`. Например, при 8 обнаруженных и 2 выживших мутантах `kill_rate` равен 80%, а `mutation_score` при неизвестном покрытии остаётся `null`. Сбой окружения не засчитывается как обнаружение. При систематических ошибках или неверной выборке тестов обычное закрытие невозможно. [Правила классификации и расчёта](.ai/framework/mutation-testing.md).

## 14. Adapter sync

Используйте `forge-sync-adapters` после изменения neutral agents/skills, model mappings, `.ai/custom/router-shared.md` или framework release. Skill показывает collision diff, пересоздаёт adapters, проверяет `AGENTS.md`, `@AGENTS.md` импорт, OpenCode agents, skills parity и обновляет `.ai/framework.lock`. `.ai/integrations/` не является render input.

## 14A. Framework upgrade с локальными интеграциями

`forge-migrate-framework` классифицирует integration files как absent/current/older-migratable/malformed/future/custom/collision. Framework bundle обновляется offline и сохраняет integrations byte-for-byte. Older-migratable schema меняется отдельным diff и approval с backup. Malformed/future/custom profile блокирует только свой consumer.

## 15. Git policy

При Epic Start агент показывает текущую ветку и состояние рабочей копии, называет базовую ревизию и предлагает отдельную ветку для всех задач эпика, например `epic/EPIC-042-login`. Можно выбрать существующую ветку или отказаться. При согласии агент переходит в выбранную ветку и запускает `epic-start EPIC-042 --branch epic/EPIC-042-login` сначала для просмотра, затем с `--apply`. Имя сохраняется в `plan.md`. Команда `context --task TASK-042` показывает фактическую и ожидаемую ветки. При расхождении агент возвращается в рабочую копию эпика перед продолжением.

После приёмки эпика агент предлагает pull request или merge request в целевую ветку с описанием изменений и результатов проверок. Публикация и слияние выполняются по правилам репозитория и с разрешения пользователя.

- `role_execution.mode` — `claude_with_codex`, `codex_with_claude` или `native_subagents`;
- `platforms.opencode.enabled` и три явных OpenCode model ID формата `provider/model-id`;
- `manual` — commit после Task Acceptance требует отдельного разрешения;
- `auto_commit_after_acceptance` — commit разрешён после clean review, testing, Task Acceptance и `DONE`.

До Task Acceptance commit запрещён. В commit нельзя включать посторонние изменения.

## 16. Проверка фреймворка

`forge-check-framework` выполняет read-only проверку: ownership и hashes, IDs, frontmatter, links и transitions, Backlog/execution alignment, adapter parity и лимит routers, восстановимость текущего gate без истории сессии. Исправления — отдельным skill через необходимые user gates.

## Память и повторное использование опыта

Forge 4.14 хранит необязательные `reusable_findings` в TASK/INV и `knowledge_refs` в использующих их записях. Вывод содержит основание, область применимости, статус (`hypothesis`, `verified`, `obsolete`) и условия перепроверки. `knowledge-check` сравнивает объявленные зависимости, но не доказывает истинность вывода; изменившиеся или неизвестные входы требуют проверки. Старые записи работают без заполнения новых полей.

При планировании, исследовании и выполнении задачи агент сначала читает явные ссылки, затем при необходимости ищет опыт в INV/ADR и завершённых TASK/PLAN/BUG. SQLite вызывается через `query`, а не на каждом ходе. `--match any` расширяет лексический поиск, `--workflow` отмечает источник вызова. `metrics` отдельно показывает вызовы поиска; это не доказательство полезного применения знаний.

Запрос «консолидируй опыт EPIC-001» вызывает `forge-consolidate-knowledge`: ограниченный обзор с предложениями и доказательствами в разговоре. Изменения применяются через существующий авторизованный workflow. Автоматическая wiki, фоновый агент, новые gates и накопление заметок в router не вводятся. Подробный контракт и формат полей: `.ai/CONVENTIONS.md`, раздел Evidence-backed knowledge.

## Модели планирования в Forge 4.18

В `.ai/project.yaml` общая настройка `groups.planning` применяется к `investigator`, `solution-architect` и `epic-planner`. Оркестратор ведёт диалог, проверяет разрешения и сохраняет решения. Архитектуру и планы предлагают агенты. Если нужная роль недоступна, этап останавливается.

Пример фрагмента конфигурации для нового проекта с Codex

```yaml
models:
  codex:
    strong: {model: gpt-6.2-sol, reasoning_effort: high}
    groups:
      planning: {model: gpt-6.3-astra}
    # При необходимости задайте отдельные поля в agents.<id>.
```

Сохраните остальные поля проекта. Значения применяются по полям в порядке приоритета `agents.<id>` → `groups.planning` → `strong`. Если группы нет, новые роли наследуют настройки `epic-planner`. При переходе на группу перенесите в неё прежние настройки планировщика, если хотите менять все три роли одновременно.

Для Claude доступна группа с полями `model` и `effort`. В native-режиме Claude сохраняет `high`. Для OpenCode укажите только `model` в формате `provider/model-id`. Индивидуальные переопределения поддерживают Codex и OpenCode.

В `claude_with_codex` внешний reviewer использует ту же пару модели и reasoning, что и Codex reviewer. Для её изменения достаточно `models.codex.agents.reviewer`. Остальные внешние роли также используют настройки соответствующего агента провайдера.

После обновления bundle выполните `forge-migrate-framework`. После изменения моделей запустите `forge-sync-adapters` и сверьте `MODELS.md`. Синхронизация обновляет и настройки в Node.js-лаунчерах.

## Forge 4.20

Работайте в целевом проекте после обновления и синхронизации адаптеров. Начните с проверки установки и очереди.

```text
python .ai/tools/forge.py doctor
python .ai/tools/forge.py next
python .ai/tools/forge.py context --task TASK-042 --stage resume
python .ai/tools/forge.py context --task TASK-042 --for reviewer
```

Указатель `next_task` требует сверки с планом, ограничениями пользователя и текущим состоянием. При наличии `next_offset` запросите следующую часть через `--offset`. До работы с исполнителем проверьте отсутствующие разделы и связанные контракты.

Для анализа влияния начните с ID требования или поиска по словам.

```text
python .ai/tools/forge.py query "начисление" --expand
python .ai/tools/forge.py impact FR-012 --depth 3 --code
python .ai/tools/forge.py section SPEC.md --line 52
python .ai/tools/forge.py architecture
```

Подставьте фактический номер строки из выдачи. Граф показывает кандидатов для проверки и источник связи. Перепроверьте вывод по коду и действующим документам. Настройки словаря, дополнительных документов и правил импортов приведены в [справке CLI](.ai/tools/USAGE.md#workflow-navigation).

Для сравнения моделей выполните `python .ai/tools/forge.py evaluate`. Команда выдаст задания и образец записи. Измерения из независимых сеансов можно сравнить через `evaluate .ai/local/trials.json`. Автоматического запуска моделей и смены провайдера нет.

<a id="forge-423"></a>
## Как проверить накопленный опыт перед изменением

Допустим, меняется формат конфигурации. Узнайте, какие выводы зависят от файла. Подставьте в следующие команды найденный ID.

```text
python .ai/tools/forge.py impact src/config.txt
python .ai/tools/forge.py query "TASK-001#RF-01"
python .ai/tools/forge.py knowledge-check "TASK-001#RF-01"
python .ai/tools/forge.py query "config accepts" --kind INV,TASK --hybrid --contracts config
```

Для точной ссылки проверьте `resolution`. При `resolved` строка с `declares` указывает на владельца, `uses` на потребителя, `corrects` на уточнение. При `ambiguous`, `missing` или `incomplete` не выбирайте запись наугад. Обнаруженные исправления требуют чтения первоисточника. Даже при `unchanged` во втором списке последнего запроса может быть новое решение, меняющее поведение.

Для ревью рабочего дерева используйте следующие команды.

```text
python .ai/tools/forge.py impact --changed --base HEAD
python .ai/tools/forge.py knowledge-health --base HEAD
python .ai/tools/forge.py knowledge-map "TASK-001#RF-01" --depth 3
```

Откройте `.ai/local/knowledge-map.html` в браузере. Выберите объект слева, затем переходите по входящим или исходящим связям. Без начального ID команда покажет общий обзор. Файл содержит локальные пути и идентификаторы. Пересоберите его после изменений, не добавляйте в Git.

Для существующего проекта `navigation-suggest` предлагает пути и синонимы из доступных Git документов в `docs/`. Проверьте назначения и перенесите только нужные значения в `navigation` файла `.ai/project.yaml`. Команда не меняет настройки.

<a id="forge-421"></a>
## Граф вызовов и проверка изменений

В `context --task TASK-015 --for reviewer` первая страница содержит `navigation` с указателями на код, тесты и документы. Посмотрите причины связей через `impact`. Примеры для проекта с модулем расчёта цены приведены ниже.

```text
python .ai/tools/forge.py impact src/pricing.py::Price.total --code --depth 4
python .ai/tools/forge.py impact --changed --depth 4
python .ai/tools/forge.py impact --changed --base main --format mermaid
```

В `analysis.callers` видны вызывающие функции, в `callees` — вызовы из выбранной функции. Поле `via` показывает предыдущий шаг, `call_line` — строку вызова. Для совпадающих имён выберите полный путь из `ambiguous`. Список `tests` помогает определить порядок проверки. Выполните весь согласованный план тестирования.

По умолчанию `--changed` сравнивает рабочее дерево с HEAD и добавляет новые файлы, которые Git не игнорирует. Для ветки укажите согласованный базовый коммит через `--base`. В `documents` проверьте разделы с пометкой `review` и уже затронутые документы `also_changed`. Forge не меняет документы и не определяет автоматически, устарели ли они.

Сверьте пропуски в `unindexed`, `truncated`, `errors` и `code_index.engines`. Python работает сразу. Для анализа вызовов JavaScript, TypeScript и Go можно установить дополнительные пакеты в окружение Forge через `python -m pip install -r .ai/tools/requirements-graph.txt`. Без них доступны относительные импорты JS/TS, Go пропускается. Подробные [ограничения и настройки](.ai/tools/USAGE.md#workflow-navigation).
