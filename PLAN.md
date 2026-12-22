# GraphRAG Analyzer — Единый Мастер-план (Free-First: Этапы 11 → 15 бесплатно, Этап 16 — платный запуск)

> Базовая точка: 55/55 тестов OK, Python + JS/TS + `.md/.txt/.rst/.docx`, SQLite FTS5 + Векторы (RRF), 6 MCP-инструментов, 1-строчный Workspace, 6-значная верификация Email, 3 тарифа + Paddle webhook, умный BYOK-детектор, CLI `init`.

## Этап 11 (БЕСПЛАТНО). «Всеядный» Мультипарсер (96% рынка кода + SQL + PDF) — ГОТОВО
- [x] 11.1. `tree-sitter` парсеры: Java, C#, C, C++, Go, Rust, PHP → `MultiLanguageParser`.
- [x] 11.2. SQL-парсер (`.sql`): таблицы (`CREATE TABLE`) и внешние ключи (`FOREIGN KEY`) + привязка функций кода к таблицам БД.
- [x] 11.3. PDF-парсер (`.pdf` через `pypdf`) + выбор режима при подключении проекта (`Авто: Код + Доки` / `Только код` / `Только документы`).
- [x] Проверка 11: автотесты на каждый язык + SQL + PDF (58/58 OK), `ruff check .`, проверка на сервере.

## Этап 12 (БЕСПЛАТНО). 3-ступенчатый Аудитор багов и логики + Киллер-фичи за $0 — ГОТОВО
- [x] 12.1. Ступень 1 (AST/SAST, $0): OWASP (секреты, SQLi, `eval`/`shell=True`/`innerHTML`, нет `timeout`), `except: pass`, цикломатическая сложность, God-функции.
- [x] 12.2. Ступень 2 (Граф + $0 фичи): Taint Flow, Детектор AI-дубликатов (`M @ M.T`), Bus Factor (`git log`), Doc Drift, What-If Симулятор.
- [x] 12.3. Ступень 3 (ИИ-Судья + Тесты + Правила): лимит `25k` токенов, кеш по `code_hash`, патчи «До/После», генератор юнит-тестов, `.graphrag/rules.md` (работает с локальным Ollama или любым ключом позже).
- [x] Проверка 12: автотесты всех детекторов, кеша и лимитов (60/60 OK) + проверка на сервере.

## Этап 13 (БЕСПЛАТНО). Локальные нейро-эмбеддинги + Адаптеры + Стенд бенчмарка — ГОТОВО
- [x] 13.1. Адаптеры провайдеров (Codestral Embed, Voyage Code, Jina, Cohere) + локальный `Qwen3-Embedding` / `nomic-embed-code` (Ollama).
- [x] 13.2. Опциональное сжатие Matryoshka (`256d–512d`) + `int8` (3.87× сжатие при 99.998% сохранении косинусной близости).
- [x] 13.3. Стенд `benchmarks/eval_embeddings.py` (кросс-языковые запросы `RU/UK/EN`: `Recall@5`, `MRR`, `NDCG@10`, скорость) — базовый прогон `hash` + FTS5: Recall@5 = 73.3%, MRR = 0.70.
- [x] Проверка 13: отчёт бенчмарка + 63/63 теста OK.

## Этап 14 (БЕСПЛАТНО). Мобильный дизайн (Телефон/Планшет) + Готовность к Paddle — ГОТОВО
- [x] 14.1. Адаптация под `375px–768px` (touch pinch/pan на графе, нижние шторки, мобильный тулбар).
- [x] 14.2. Секция Pricing на лендинге + `/terms`, `/privacy`, `/refund`.
- [x] 14.3. Фронтенд `Paddle.js` Checkout (активируется сразу при появлении токена в Этапе 16).
- [x] Проверка 14: 65/65 тестов OK, `ruff check .`, перезапуск локального сервера.

## Этап 15 (БЕСПЛАТНО). Квоты, Лицензии ($149 Local), CI Gate, Docker и Базовая Безопасность — ГОТОВО
- [x] 15.1. Жёсткие квоты тарифов в `auth.db` + лицензии Local Lifetime (`POST /api/license/verify` + 7-дневный оффлайн-токен) + сброс пароля по 6-значному коду.
- [x] 15.2. CLI `graphrag check --fail-on-critical` + `docker-compose.yml` + `Caddyfile` + `.env.example` + автоочистка старых временных проектов (TTL).
- [x] 15.3. Базовая проверка безопасности (brute-force lockouts, CSP с `cdn.paddle.com`, счётчик квот и активация ключа в UI, `tests/test_stage_15_prod_ready.py`).
- [x] Проверка 15: все автотесты (68/68 OK), `ruff check .`, перезапуск локального сервера с `.env`.

## Этап 15.5 (БАГФИКСЫ И HARDENING). Доведение сайта и Python-ядра до продакшен-готовности — ГОТОВО
- [x] **15.5.1. Безопасность конфигурации:** очистить `.env.example` от реальных/тестовых ключей и OAuth-секретов (заменить на пустые шаблоны); в `web/auth.py` запретить дефолтный fallback `_license_secret` при `GRAPHRAG_CLOUD_MODE=1`.
- [x] **15.5.2. Фикс Docker + Caddy + портов:** синхронизировать порт `8010` между `Dockerfile`, `docker-compose.yml` (`expose`, `healthcheck`) и `Caddyfile` (`reverse_proxy`).
- [x] **15.5.3. Зависимости мультиязычности:** добавить `tree-sitter` (и языковые грамматики) + `pypdf` в `pyproject.toml` (`[polyglot]` / `[all]`) и в `Dockerfile`, чтобы `MultiLanguageParser` работал из коробки.
- [x] **15.5.4. Email-контур (Resend) и верификация:** исправить рассогласование `EMAIL_FROM` vs `RESEND_FROM_EMAIL` в `web/app.py`; добавить проверку `email_verified` для облачных/платных операций (при `GRAPHRAG_CLOUD_MODE=1`).
- [x] **15.5.5. Биллинг (Paddle) и лицензии (`GR-LOCAL-...`):**
  - добавить таблицу `processed_events` в `auth.db` для идемпотентности webhook;
  - поддержать `transaction.completed` в `/api/billing/paddle/webhook` с автогенерацией `GR-LOCAL-...` ключа и отправкой на email;
  - унифицировать env-переменные `PADDLE_PRICE_ID_PRO` / `PADDLE_PRICE_ID_LOCAL` и добавить CLI-команду `graphrag license issue`.
- [x] **15.5.6. Защита и дисциплина ядра (из `code_artifact.md` в Python-слой):**
  - `pre-flight` фильтр секретов (`[REDACTED:<type>]`) до записи в `SQLite/FTS5` и до выдачи в MCP/LLM;
  - `budget_tokens` (ограничение объёма ответа) и плоские схемы без корневых `anyOf` в `mcp_server.py`;
  - команда `graphrag doctor` (диагностика `SQLite`, `tree-sitter`, `git`, ключей и сети) + флаг `--offline` + append-only `.graphrag/audit.jsonl`.
- [x] **Проверка 15.5:** установка `pytest` + `ruff`, полный прогон всех автотестов (74/74 OK), `ruff check .`.

## Этап 15.6 (LOCAL-FIRST HARDENING). Перенос локальных фич из `code_artifact.md` в Python — ГОТОВО
- [x] **15.6.1.** Безопасный Git-ридер (`core.fsmonitor=false`, `protocol.ext.allow=never`), `realpath jail` (`ensure_in_jail`) и `--print-network-paths`.
- [x] **15.6.2.** Clean-room `distill_log` (сжатие шумных логов тестов/сборок) + `Loop-Breaker` в `mcp_server.py`.
- [x] **15.6.3.** `hard cost-cap` (`BudgetGuard`) + мягкая деградация `drop-to-light-review` в `run_deep_llm_audit` с записью в `.graphrag/audit.jsonl`.
- [x] **15.6.4.** CLI `debug-bundle` (без секретов), атомарный `install` / `uninstall` (маркерные блоки `<!-- graphrag:start/end -->` + `.bak` бэкап).
- [x] **Проверка 15.6:** автотесты `test_stage_15_6_local_features.py`, полный `pytest` (78/78 OK) и `ruff check .`.

## Этап 15.7 (UI/UX РЕДИЗАЙН). Приведение интерфейса к Deep Research и правки по скриншотам
- [x] **15.7.1.** Типографика (`Inter` + `JetBrains Mono` только для кода/путей), цвета Obsidian/Ivory по WCAG AA, отступы от кнопки AI-поддержки.
- [x] **15.7.2.** Единые контролы окон (`Назад`, `Свернуть`, `Развернуть`, `Закрыть`), исправление сдвига в правой шторке, сброс фокуса графа при закрытии.
- [x] **15.7.3.** Убрать `[WARNING]`/`[CRITICAL]` в квадратных скобках (цветные бейджи), перевести `Hotspots` и ошибки на RU/UK/EN.
- [x] **15.7.4.** Progressive Disclosure для сложных настроек (`alpha`, `hops`, `max_nodes`) и актуализация текстов главной страницы.
- [x] **Проверка 15.7:** полный `pytest` (вкл. проверку 0 `innerHTML`), `ruff check .` и перезапуск сервера `127.0.0.1:8010`.

## Этап 15.8 (ПОЛНЫЙ ВИЗУАЛЬНЫЙ РЕДИЗАЙН). Лендинг, Header, Hero, Security и Footer
- [x] **15.8.1.** Кнопка `AI Поддержка` перенесена в верхнюю панель (`#topbar`), убраны любые перекрытия футера и контролов графа.
- [x] **15.8.2.** Перестроен Hero (2 колонки, 1 акцентная кнопка, копируемая CLI-команда, строка доверия, живое превью `graphrag doctor` / `diff_impact`).
- [x] **15.8.3.** Удалены AI-штампы (`01 / Подход`, `02 / Пайплайн`, гигантские цифры), добавлены полоса совместимости IDE/языков, блок `Security & Zero-Code-Upload` и 4-колоночный Footer.
- [x] **Проверка 15.8:** полный `pytest` и `ruff check .` после правок.

## Этап 15.10 (РЕАЛИЗОВАН — РЕДИЗАЙН ПО ТЗ). Obsidian Editorial & Верифицируемый Workspace
- [x] 15.10.1. Дизайн-токены `styles.css` (`Obsidian Editorial` Dark/Light, `Hanken Grotesk` + `JetBrains Mono` локально, шкала радиусов `10/6/4px`, `prefers-reduced-motion`, отключение 3D/частиц под текстом лендинга).
- [x] 15.10.2. Лендинг `index.html` + `i18n.js`: `#topbar` до 6 элементов, интерактивный Hero мини-граф `auth.py` с квитанцией `EXTRACTED`, асимметричный `#features`, таблица Zero-Code-Upload `#security`, модульный `PRICING_CONFIG`, неперекрывающий `#btn-support-fab`.
- [x] 15.10.3. Workspace `workspace.js`: перенос всех hex в `cssVar(...)`, 3-зонный `.ws-toolbar`, `#ws-bridge-status`, 3-ступенчатый LOD + `Intent Trace`, клавиатура (`Ctrl+K`/`Esc`/стрелки), Progressive Disclosure и инспектор с бейджами `EXTRACTED`/`INFERRED`/`UNKNOWN` и кликабельными квитанциями.
- [x] 15.10.4. Верификация (`node --check`, `pytest`, `ruff check`) и таблица доказательств.

## Этап 15.11 (ТЕКУЩИЙ — ГИБРИД OBSIDIAN & GOLD). Самородок + Паутина + Живой срез + Чистый Workspace
- [x] 15.11.1. Сохранены `Obsidian & Gold` (`#0d1117` + `#e6cfa0`), 3D золотой самородок (`liquid_gold_gl.js`) и летающая паутина (`hero3d.js`) + добавлена локальная защита читаемости текста (`.hero-copy::before` + усиленный `.ambient-halo` на `<= 900px`).
- [x] 15.11.2. В `#topbar` язык сжат в выпадающее меню `RU ▾`, тема — в иконку `☾`; статическая карточка Hero заменена на золотой интерактивный мини-граф `#hero-live-slice` (`auth.py` + `EXTRACTED`-квитанция); `#security` оформлен как 3-строчная матрица.
- [x] 15.11.3. Workspace: 3-зонный `.ws-toolbar` (`#ws-bridge-status`, `Ctrl K`, 4 кнопки), нижний стек `.ws-util-dock` со сворачиваемой легендой, `Intent Trace`, 3-ступенчатый LOD и `EXTRACTED`-квитанции.

## Этап 16 (ФИНАЛ — ИНФРАСТРУКТУРА). Платный запуск в рынок
- [ ] 16.1. Покупка домена + VPS + ротация и настройка боевых ключей (`Resend` + домен, `OAuth Google/GitHub`, `Paddle` sandbox → prod, `GEMINI_API_KEY` для Pro).
- [ ] 16.2. Прогон платных Code-эмбеддингов (Codestral / Voyage / OpenAI / Gemini) на нашем стенде и выбор лучшего дефолта для Pro.
- [ ] 16.3. Подключение боевого Paddle + финальный смоук-тест на живом HTTPS-домене.

## Этап 15.41 (ГОТОВО). GitHub PR-бот и CI Gate ($0)
- [x] 15.41.1. Ядро `build_pr_review_report` + `format_pr_review_markdown` (`analysis/pr_review.py`): связывает `git diff` blast radius с SAST/Taint-аудитом изменённых файлов.
- [x] 15.41.2. Команды CLI `graphrag pr-review` (`--base`, `--lang`, `--fail-on`, `--markdown-out`, `--json`) и `graphrag init-ci` + эндпоинт `GET /api/pr-review`.
- [x] 15.41.3. Автотесты PR-ревью (`tests/test_pr_review.py`).

## Этап 15.42 (ГОТОВО). Кросс-языковые HTTP/API-связи и парсер конфигов/инфры
- [x] 15.42.1. Связывание клиентских `fetch`/`axios`/`httpx` вызовов с бэкенд-маршрутами `@app.get`/`@router.post` в `graph/builder.py`.
- [x] 15.42.2. Парсер `ConfigInfraParser` (`parsers/config_parser.py`) для `Dockerfile`, `docker-compose.yml`, `.github/workflows/*.yml`, `pyproject.toml`, `package.json`.
- [x] 15.42.3. Автотесты (`tests/test_cross_lang_and_configs.py`).

## Этап 15.43 (ЗАВЕРШЁН). Каноническая сетка тарифов, FinOps-стопы и технические фиксы
- [x] 15.43.1. Канонические планы (`free`, `solo_pro`, `cloud_freelance`, `small_team` flag), `normalize_plan_id`, `PLAN_ENTITLEMENTS`, облачные квоты и привязка `transaction_id`/`customer_id` для Paddle refund/adjustment.
- [x] 15.43.2. `BudgetGuard` (5 типов токенов, `blocklist`, `drop-to-light-review`), MCP `LoopBreaker`, `PRAGMA busy_timeout`, фикс `export_graphml` и `SIGTERM` дочерних процессов.
- [x] 15.43.3. Обновление `#pricing`, сравнительной таблицы подписок и блока скачивания CLI/MCP в `index.html` + `i18n.js`.
- [x] 15.43.4. Обновление/добавление тестов, `ruff check`, `pytest` (обычный + `GRAPHRAG_OFFLINE=1`).

## Этап 15.46 (ЗАВЕРШЁН). Профиль пользователя (/settings/profile, 6 разделов, Popover, GDPR/Paddle)
- [x] 15.46.1. Трёхуровневый контейнер (Popover + `/settings/profile` shell `Obsidian/Ivory`, `Ctrl+,` / `Esc`) и Раздел 1 (Профиль, привязанные OAuth/пароль, `409 single_method_locked`).
- [x] 15.46.2. Раздел 2 (`sudo mode` 15 мин, таблица активных `HttpOnly`-сессий, `session_generation`, `Clear-Site-Data`, фундамент `totp_enabled`) и Раздел 5 (уведомления + телеметрия `DO_NOT_TRACK`/`--offline`).
- [x] 15.46.3. Раздел 3 (PAT CLI/MCP токены, BYOK-гигиена `auto-trim`/`sk-ant-`, FinOps `BudgetGuard`) и Раздел 4 (таблица квот `<80%`/`80-99%`/`100%` и клиентские профили).
- [x] 15.46.4. Раздел 6 (Paddle Customer Portal, GDPR `.zip` экспорт, Danger Zone `role="alertdialog"` с 5 проверками) + полные тесты (`ruff`, `pytest`, `node --check`).

## Этап 17 (В РАБОТЕ — RUST CORE). Вынос горячего ядра на Rust по `code_artifact.md`
- [x] 17.1a. Создан clean-room Rust-каркас (`rust_core/`: `Cargo.toml`, `deny.toml` SPDX-гейт, параллельный `ignore` + `rayon` сканер, `SQLite WAL + FTS5`, `Path-Keyed Tombstone`, юнит-тест).
- [x] 17.1b. Установка `rustup` / MSVC Build Tools на Windows и сборка `cargo test` + `cargo build --release` + замер скорости vs Python (`128` файлов / `666` AST-символов + FTS5 за `146.7 мс`).
- [ ] 17.2. `Tree-sitter` парсинг на Rust, `Shared Base + Worktree Delta`, 5 плоских MCP-тулзов, `System 1` pre-commit хук.

## Этап 18 (ЗАВЕРШЁН — DESKTOP APP). Нативное Desktop-приложение на Tauri v2 (Windows / macOS / Linux)
- [x] 18.1. **Режим запуска Desktop в UI (`index.html` / `workspace.js`):** при запуске внутри Tauri (`window.__TAURI_INTERNALS__` или `?desktop=1`) автоматически открывать сразу `#workspace-shell` (граф, выбор папки, аудит, MCP, настройки) без маркетингового лендинга.
- [x] 18.2. **Упаковка Python-бэкенда (Sidecar):** сборка автономного бинарника `graphrag-server` (PyInstaller `--onefile`) + запуск на свободном локальном порту с чистым завершением при закрытии окна.
- [x] 18.3. **Каркас Tauri v2 (`desktop/`):** Rust-оболочка (`src-tauri/`) с запуском sidecar-сервера, ожиданием `/api/health`, открытием главного окна и иконкой приложения.
- [x] 18.4. **Локальная сборка Windows + CI для macOS/Linux:** локальный `npx tauri build` для Windows (`GraphRAG_0.1.0_x64-setup.exe` и `.msi`), GitHub Actions workflow (`.github/workflows/desktop-release.yml`) для Windows + macOS (`.dmg`) + Linux (`.AppImage` / `.deb`), и обновление блока скачивания на сайте под 3 ОС.

## Этап 19 (В РАБОТЕ — DESKTOP UX ПО MASTER ТЗ). Идеологический IDE-каркас Desktop-приложения
- [ ] 19.1. Выделенный Desktop-интерфейс (`/desktop` → `desktop.html`, `desktop.css`) в темах **Obsidian Slate** (`#0D1117`/`#131820`) и **Warm Technical Paper** (`#FFFFFF`/`#F5F7FA`), шрифты `Inter` + `JetBrains Mono` (`tabular-nums`, `Ґ/ґ, Є/є, І/і, Ї/ї`), `prefers-reduced-motion`, `scroll-margin-block: 48px`.
- [ ] 19.2. Каркас из 3 док-панелей + Center Stage + Status Bar (`desktop.js`): `Titlebar` (Project Switcher, `@branch/@commit`, индексатор, `⌘K` Command Palette, `⌘P` Quick Open), `Left Dock` (`⌘B`, дерево репо, срезы, фильтры 4 тегов), `Center Stage` (**Graph / Tree / Diff / Code** с единым курсором `selectedEntityId + pinnedCommit`), `Right Dock Inspector` (квитанции `path:lineStart-lineEnd @shortSHA`, 4 эпистемических тега `EXTRACTED / INFERRED / AMBIGUOUS / UNKNOWN`, вкладки `Code / Blast Radius / Tests / AI Context`), `Bottom Dock` (`⌘J`, скрыт по умолчанию), `Status Bar` (5 слотов).
- [ ] 19.3. Маршрут `/desktop` в `web/app.py` (+ `/api/git/status` для `@branch/@shortSHA`), обновление `desktop/src-tauri/src/main.rs` на `http://127.0.0.1:{port}/desktop`.
- [ ] 19.4. Проверка (`node --check`, `ruff check`, `pytest`), пересборка sidecar + `npx tauri build` и запуск окна для визуальной проверки.

## Этап 20 (ГОТОВО — СХЕМЫ И ЭКСПОРТ). Визуальные схемы логики (Flowchart / Sequence / Architecture) и экспорт графа
- [x] 20.1. **Бэкенд-ядро схем (`$0` оффлайн + опциональный LLM + кэш):** единый JSON-каркас (`nodes`, `edges`, `groups`, `branches`) и детерминированные генераторы без LLM для 3 типов (`flowchart`, `sequence`, `architecture`); опциональное LLM-улучшение подписей поверх готового каркаса с кэшем в SQLite (`index.db`) и авто-откатом на `$0`-схему; эндпоинт `/api/diagram` с сохранением обратной совместимости `/api/export/mermaid` и `/api/flow`.
- [x] 20.2. **Локальный рендер в Web и Desktop (`Mermaid.js`):** локальный `mermaid.min.js` в `web/static/vendor/` (`securityLevel: 'strict'`, оффлайн + CSP), вкладка/режим схем (`Flowchart | Sequence | Architecture`) в `workspace.js` и `desktop.js`, визуальный рендер Mermaid в Project Brief и `Flow` вместо сырого `<pre>`, клик по блоку схемы → переход к узлу/коду.
- [x] 20.3. **Экспорт схем и 2D-графа:** для схем — `.mmd`, `.svg`, `.png`; для 2D-графа (`<canvas>`) — `.png`, `.svg`, `.json` / `.graphml`.
- [x] 20.4. **Верификация:** автотесты 3 типов схем (`$0`, fallback, кэш), `ruff check .`, `node --check`, `unittest` (`test_stage_20_diagrams` + `test_web_api`).

## Этап 20.5 (ГОТОВО — ПОЛИРОВКА САЙТА). Золото-чёрная тема схем, прямые линии, поэтапная анимация, 4 направления и единый экспорт
- [x] 20.5.1. **Бэкенд:** добавить `direction` (`TD | BT | LR | RL`) и строгую нотацию 6 фигур (`entry/output` овал, `branch/security` ромб, `input` параллелограмм, `storage` цилиндр, `class` двойной прямоугольник, `logic` прямоугольник) в `diagrams.py` и `/api/diagram`.
- [x] 20.5.2. **Рендер и экспорт (`diagram_studio.js`):** золото-чёрная / кремово-золотая палитра Mermaid (`theme: "base"`), прямые линии (`curve: "linear"`), поэтапная анимация появления узлов и связей, выбор фона при экспорте (`transparent | dark | light`).
- [x] 20.5.3. **UI сайта (`index.html`, `styles.css`, `workspace.js`):** убрать синий фон (`var(--bg)`/`var(--bg-soft)`), убрать лишние кнопки из верхнего ряда в единое плавное меню `Экспорт ▾`, добавить 4 кнопки направления, легенду фигур и открытие правого инспектора кода по клику на блок прямо поверх схемы.
- [x] 20.5.4. **Верификация и запуск:** `ruff check .`, `node --check`, `pytest`, запуск локального сервера на `127.0.0.1:8010`.

## Этап 20.6 (ГОТОВО — ГЛУБИНА И КОМПОНОВКА). Детализация до 120 узлов, перенос AI/Глубины в капсулу схемы и расширение нижней строки поиска
- [x] 20.6.1. **Бэкенд:** поднять лимит `max_nodes` до `120` в `diagrams.py` и `/api/diagram`, расширить обход ветвлений в `_collect_execution_subgraph` для глубокого спуска до функций.
- [x] 20.6.2. **UI и управление:** убрать `Глубина` и `AI` из нижней строки `.ws-spotlight`, в режиме `Схемы` скрыть `Код | Сценарий` и расширить нижнюю панель до `1080px` (`calc(100vw - 380px)`); перенести выбор детализации (`Обзор / Средне / Детально / Максимум`) и тумблер `AI` (с авто-включением при наличии ключа/Ollama) в `.diagram-pill`.
- [x] 20.6.3. **Верификация:** `ruff check .`, `pytest`, перезапуск сервера и визуальная проверка в браузере.

## Этап 21 (ГОТОВО — ИЗОЛЯЦИЯ САЙТА И ПРИЛОЖЕНИЯ). Физическое разделение кода сайта и Desktop-приложения
- [x] 21.1. **Разделение каталогов:** разнести `web/static/` на 3 независимые папки: `web/site/` (только сайт), `web/desktop_ui/` (только `/desktop`), `web/shared/` (`vendor/`, `diagram_studio.js`, `fonts/`, `favicon.svg`).
- [x] 21.2. **Роутинг и ассеты:** обновить `web/app.py` (`/static/site`, `/static/desktop`, `/static/shared`, `/`, `/desktop`), пути в `index.html` и `desktop.html`, убрать `#desktop-welcome` переключение с сайта (`isDesktopApp = false`).
- [x] 21.3. **Верификация:** обновить `test_web_api.py` и `test_stage_20_diagrams.py`, прогнать `ruff check .` и полный `pytest` (`108/108`), проверить `/` и `/desktop` в браузере (`0` 404/500).
