from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Any

from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore

_CAMEL_RE = re.compile(r"([a-z0-9])([A-Z])")

_ACTION_MAP: dict[str, dict[str, str]] = {
    "get": {"ru": "Получение", "uk": "Отримання", "en": "Get"},
    "set": {"ru": "Установка", "uk": "Встановлення", "en": "Set"},
    "list": {"ru": "Список", "uk": "Список", "en": "List"},
    "load": {"ru": "Загрузка", "uk": "Завантаження", "en": "Load"},
    "save": {"ru": "Сохранение", "uk": "Збереження", "en": "Save"},
    "upsert": {"ru": "Обновление", "uk": "Оновлення", "en": "Upsert"},
    "create": {"ru": "Создание", "uk": "Створення", "en": "Create"},
    "add": {"ru": "Добавление", "uk": "Додавання", "en": "Add"},
    "build": {"ru": "Построение", "uk": "Побудова", "en": "Build"},
    "parse": {"ru": "Разбор", "uk": "Розбір", "en": "Parse"},
    "extract": {"ru": "Извлечение", "uk": "Вилучення", "en": "Extract"},
    "safe": {"ru": "Безопасная обработка", "uk": "Безпечна обробка", "en": "Safe handling"},
    "validate": {"ru": "Проверка", "uk": "Перевірка", "en": "Validate"},
    "check": {"ru": "Проверка", "uk": "Перевірка", "en": "Check"},
    "verify": {"ru": "Верификация", "uk": "Верифікація", "en": "Verify"},
    "enforce": {"ru": "Контроль", "uk": "Контроль", "en": "Enforce"},
    "register": {"ru": "Регистрация", "uk": "Реєстрація", "en": "Register"},
    "login": {"ru": "Вход в аккаунт", "uk": "Вхід в акаунт", "en": "Sign in"},
    "logout": {"ru": "Выход из аккаунта", "uk": "Вихід з акаунта", "en": "Sign out"},
    "oauth": {"ru": "OAuth-вход", "uk": "OAuth-вхід", "en": "OAuth sign-in"},
    "index": {"ru": "Индексация", "uk": "Індексація", "en": "Index"},
    "query": {"ru": "Поиск", "uk": "Пошук", "en": "Query"},
    "search": {"ru": "Поиск", "uk": "Пошук", "en": "Search"},
    "embed": {"ru": "Векторизация", "uk": "Векторизація", "en": "Embed"},
    "render": {"ru": "Отрисовка", "uk": "Відмальовування", "en": "Render"},
    "serve": {"ru": "Запуск сервера", "uk": "Запуск сервера", "en": "Serve"},
    "start": {"ru": "Запуск", "uk": "Запуск", "en": "Start"},
    "stop": {"ru": "Остановка", "uk": "Зупинка", "en": "Stop"},
    "watch": {"ru": "Слежение за файлами", "uk": "Стеження за файлами", "en": "Watch files"},
    "stream": {"ru": "Потоковая передача", "uk": "Потокова передача", "en": "Stream"},
    "answer": {"ru": "Ответ пользователю", "uk": "Відповідь користувачу", "en": "Answer user"},
    "summarize": {"ru": "Сводка", "uk": "Зведення", "en": "Summarize"},
    "synthesize": {"ru": "Синтез", "uk": "Синтез", "en": "Synthesize"},
    "format": {"ru": "Форматирование", "uk": "Форматування", "en": "Format"},
    "collect": {"ru": "Сбор", "uk": "Збір", "en": "Collect"},
    "resolve": {"ru": "Определение", "uk": "Визначення", "en": "Resolve"},
    "connect": {"ru": "Подключение", "uk": "Підключення", "en": "Connect"},
    "hash": {"ru": "Хеширование", "uk": "Хешування", "en": "Hash"},
    "allow": {"ru": "Проверка лимита", "uk": "Перевірка ліміту", "en": "Rate-limit check"},
    "pick": {"ru": "Выбор", "uk": "Вибір", "en": "Pick"},
    "toggle": {"ru": "Переключение", "uk": "Перемикання", "en": "Toggle"},
    "activate": {"ru": "Активация", "uk": "Активація", "en": "Activate"},
    "export": {"ru": "Экспорт", "uk": "Експорт", "en": "Export"},
    "handle": {"ru": "Обработка", "uk": "Обробка", "en": "Handle"},
    "run": {"ru": "Выполнение", "uk": "Виконання", "en": "Run"},
    "init": {"ru": "Инициализация", "uk": "Ініціалізація", "en": "Initialize"},
}

_NOUN_MAP: dict[str, dict[str, str]] = {
    "graph": {"ru": "графа связей", "uk": "графа зв'язків", "en": "dependency graph"},
    "node": {"ru": "узла", "uk": "вузла", "en": "node"},
    "nodes": {"ru": "узлов", "uk": "вузлів", "en": "nodes"},
    "edge": {"ru": "связи", "uk": "зв'язку", "en": "edge"},
    "project": {"ru": "проекта", "uk": "проєкту", "en": "project"},
    "projects": {"ru": "проектов", "uk": "проєктів", "en": "projects"},
    "repo": {"ru": "репозитория", "uk": "репозиторію", "en": "repository"},
    "repository": {"ru": "репозитория", "uk": "репозиторію", "en": "repository"},
    "git": {"ru": "Git-репозитория", "uk": "Git-репозиторію", "en": "Git repository"},
    "url": {"ru": "ссылки", "uk": "посилання", "en": "URL"},
    "zip": {"ru": "ZIP-архива", "uk": "ZIP-архіву", "en": "ZIP archive"},
    "file": {"ru": "файла", "uk": "файлу", "en": "file"},
    "files": {"ru": "файлов", "uk": "файлів", "en": "files"},
    "folder": {"ru": "папки", "uk": "папки", "en": "folder"},
    "directory": {"ru": "каталога", "uk": "каталогу", "en": "directory"},
    "auth": {"ru": "авторизации", "uk": "авторизації", "en": "authentication"},
    "user": {"ru": "пользователя", "uk": "користувача", "en": "user"},
    "session": {"ru": "сессии", "uk": "сесії", "en": "session"},
    "password": {"ru": "пароля", "uk": "пароля", "en": "password"},
    "token": {"ru": "токена", "uk": "токена", "en": "token"},
    "plan": {"ru": "тарифа", "uk": "тарифу", "en": "plan"},
    "plans": {"ru": "тарифов", "uk": "тарифів", "en": "plans"},
    "billing": {"ru": "оплаты", "uk": "оплати", "en": "billing"},
    "checkout": {"ru": "оформления подписки", "uk": "оформлення підписки", "en": "checkout"},
    "quota": {"ru": "квоты тарифа", "uk": "квоти тарифу", "en": "plan quota"},
    "embedding": {"ru": "эмбеддингов", "uk": "ембедингів", "en": "embeddings"},
    "embeddings": {"ru": "эмбеддингов", "uk": "ембедингів", "en": "embeddings"},
    "vector": {"ru": "векторов", "uk": "векторів", "en": "vectors"},
    "model": {"ru": "модели ИИ", "uk": "моделі ШІ", "en": "AI model"},
    "models": {"ru": "моделей ИИ", "uk": "моделей ШІ", "en": "AI models"},
    "provider": {"ru": "провайдера ИИ", "uk": "провайдера ШІ", "en": "AI provider"},
    "llm": {"ru": "языковой модели", "uk": "мовної моделі", "en": "LLM"},
    "mcp": {"ru": "MCP-интерфейса", "uk": "MCP-інтерфейсу", "en": "MCP interface"},
    "config": {"ru": "конфигурации", "uk": "конфігурації", "en": "configuration"},
    "impact": {"ru": "радиуса влияния", "uk": "радіусу впливу", "en": "impact radius"},
    "context": {"ru": "контекста", "uk": "контексту", "en": "context"},
    "neighborhood": {"ru": "окрестности графа", "uk": "околу графа", "en": "graph neighborhood"},
    "job": {"ru": "фоновой задачи", "uk": "фонової задачі", "en": "background job"},
    "support": {"ru": "поддержки", "uk": "підтримки", "en": "support"},
    "chat": {"ru": "чата", "uk": "чату", "en": "chat"},
    "attachment": {"ru": "вложения", "uk": "вкладення", "en": "attachment"},
    "flow": {"ru": "бизнес-сценария", "uk": "бізнес-сценарію", "en": "business flow"},
    "store": {"ru": "хранилища данных", "uk": "сховища даних", "en": "data store"},
    "sqlite": {"ru": "базы SQLite", "uk": "бази SQLite", "en": "SQLite store"},
    "db": {"ru": "базы данных", "uk": "бази даних", "en": "database"},
    "parser": {"ru": "парсера кода", "uk": "парсера коду", "en": "code parser"},
    "ast": {"ru": "синтаксиса кода", "uk": "синтаксису коду", "en": "code syntax"},
    "manager": {"ru": "менеджера", "uk": "менеджера", "en": "manager"},
    "watcher": {"ru": "мониторинга файлов", "uk": "моніторингу файлів", "en": "file watcher"},
    "limiter": {"ru": "ограничителя запросов", "uk": "обмежувача запитів", "en": "rate limiter"},
    "server": {"ru": "сервера", "uk": "сервера", "en": "server"},
    "app": {"ru": "веб-приложения", "uk": "веб-застосунку", "en": "web application"},
    "health": {"ru": "состояния системы", "uk": "стану системи", "en": "system health"},
    "meta": {"ru": "метаданных", "uk": "метаданих", "en": "metadata"},
    "cache": {"ru": "кеша", "uk": "кешу", "en": "cache"},
    "cached": {"ru": "кеша", "uk": "кешу", "en": "cache"},
    "hashes": {"ru": "контрольных сумм", "uk": "контрольних сум", "en": "hashes"},
    "state": {"ru": "состояния", "uk": "стану", "en": "state"},
    "request": {"ru": "запроса", "uk": "запиту", "en": "request"},
    "test": {"ru": "теста", "uk": "тесту", "en": "test"},
    "kb": {"ru": "базы знаний", "uk": "бази знань", "en": "knowledge base"},
}

_SUBSYSTEM_RULES: list[tuple[tuple[str, ...], dict[str, tuple[str, str]]]] = [
    (
        ("web/app", "web/static", "api", "serve"),
        {
            "ru": ("Веб-интерфейс и API", "Приём запросов пользователей, отдача интерфейса и маршрутизация операций."),
            "uk": ("Веб-інтерфейс та API", "Прийом запитів користувачів, віддача інтерфейсу та маршрутизація операцій."),
            "en": ("Web Interface & API", "Handles user requests, serves the interactive UI, and routes operations."),
        },
    ),
    (
        ("auth", "security", "limiter"),
        {
            "ru": ("Аккаунты, доступ и защита", "Регистрация, вход, OAuth, сессии, квоты тарифов и защита от атак."),
            "uk": ("Акаунти, доступ і захист", "Реєстрація, вхід, OAuth, сесії, квоти тарифів та захист від атак."),
            "en": ("Accounts, Access & Security", "Registration, login, OAuth, sessions, plan quotas, and rate limiting."),
        },
    ),
    (
        ("projects", "jobs", "watcher"),
        {
            "ru": ("Управление проектами и фоновая индексация", "Подключение GitHub/ZIP/локальных папок, фоновые задачи и авто-обновление."),
            "uk": ("Керування проєктами та фонова індексація", "Підключення GitHub/ZIP/локальних папок, фонові задачі та авто-оновлення."),
            "en": ("Project Intake & Background Indexing", "GitHub/ZIP/local onboarding, 2-phase background jobs, and live file watching."),
        },
    ),
    (
        ("parser", "ast"),
        {
            "ru": ("Разбор исходного кода", "Извлечение классов, методов, функций, импортов и вызовов из файлов проекта."),
            "uk": ("Розбір вихідного коду", "Вилучення класів, методів, функцій, імпортів і викликів із файлів проєкту."),
            "en": ("Source Code Parsing", "Extracts classes, methods, functions, imports, and call sites from source files."),
        },
    ),
    (
        ("graph", "builder"),
        {
            "ru": ("Построение графа и PageRank", "Связывание вызовов и наследования в единую карту зависимостей."),
            "uk": ("Побудова графа та PageRank", "Зв'язування викликів і наслідування в єдину карту залежностей."),
            "en": ("Graph Builder & PageRank", "Resolves calls and inheritance into a weighted dependency map."),
        },
    ),
    (
        ("storage", "sqlite", "db"),
        {
            "ru": ("Хранилище данных и кеш векторов", "Сохранение графа, хешей файлов и векторных эмбеддингов в SQLite."),
            "uk": ("Сховище даних і кеш векторів", "Збереження графа, хешів файлів і векторних ембедингів у SQLite."),
            "en": ("Storage & Vector Cache", "Persists graph topology, file hashes, and float32 embeddings in SQLite."),
        },
    ),
    (
        ("provider", "gemini", "openai", "ollama", "local"),
        {
            "ru": ("Провайдеры ИИ и эмбеддингов", "Подключение облачных (Gemini, OpenAI) и локальных (Ollama, Hash) моделей."),
            "uk": ("Провайдери ШІ та ембедингів", "Підключення хмарних (Gemini, OpenAI) і локальних (Ollama, Hash) моделей."),
            "en": ("AI & Embedding Providers", "Adapters for cloud (Gemini, OpenAI) and local (Ollama, Hash) models."),
        },
    ),
    (
        ("retrieval", "engine", "flow", "humanizer"),
        {
            "ru": ("Поиск, сжатие контекста и сценарии", "Гибридный поиск по графу, сжатие контекста для LLM и генерация бизнес-сценариев."),
            "uk": ("Пошук, стиснення контексту та сценарії", "Гібридний пошук по графу, стиснення контексту для LLM і генерація бізнес-сценаріїв."),
            "en": ("Retrieval, Compression & Flows", "Hybrid graph search, LLM context compression, and plain-language flow synthesis."),
        },
    ),
    (
        ("support", "mcp", "cli"),
        {
            "ru": ("Интеграции: MCP-сервер, CLI и AI-поддержка", "Подключение AI-агентов (Cursor/Antigravity), терминал и виджет поддержки."),
            "uk": ("Інтеграції: MCP-сервер, CLI та AI-підтримка", "Підключення AI-агентів (Cursor/Antigravity), термінал і віджет підтримки."),
            "en": ("Integrations: MCP, CLI & AI Support", "IDE agent tools (Cursor/Antigravity), CLI commands, and site support chat."),
        },
    ),
    (
        ("tests", "diploma"),
        {
            "ru": ("Тесты и исследовательские модули", "Автоматическая проверка корректности, безопасности и метрик качества."),
            "uk": ("Тести та дослідницькі модулі", "Автоматична перевірка коректності, безпеки та метрик якості."),
            "en": ("Tests & Research Benchmarks", "Automated verification of correctness, security, and quality metrics."),
        },
    ),
]


def _split_symbol_words(symbol: str) -> list[str]:
    clean = symbol.replace(".", "_").replace("::", "_")
    spaced = _CAMEL_RE.sub(r"\1_\2", clean)
    return [w.lower() for w in spaced.split("_") if w and w not in ("self", "api", "def", "class", "src")]


def _extract_docstring_first_sentence(code: str) -> str:
    if not code:
        return ""
    try:
        tree = ast.parse(code)
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                doc = ast.get_docstring(node)
                if doc:
                    first = doc.strip().splitlines()[0].strip()
                    if len(first) >= 8:
                        return first[:150]
    except SyntaxError:
        pass
    return ""


def humanize_node(attrs: dict[str, Any], lang: str = "ru") -> tuple[str, str]:
    """Generate a specific, readable human title and summary for a code graph node."""
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    name = str(attrs.get("name", "") or attrs.get("qualified_name", "")).strip()
    entity_type = str(attrs.get("entity_type", "unknown"))
    code = str(attrs.get("code", ""))

    words = _split_symbol_words(name)
    action_txt = ""
    nouns: list[str] = []

    for w in words:
        if not action_txt and w in _ACTION_MAP:
            action_txt = _ACTION_MAP[w][use_lang]
            continue
        if w in _NOUN_MAP:
            mapped = _NOUN_MAP[w][use_lang]
            if mapped not in nouns:
                nouns.append(mapped)

    if action_txt and nouns:
        title = f"{action_txt} {' '.join(nouns[:2])}"
    elif nouns:
        # Capitalize clean natural phrase without robotic "Компонент:" / "Блок:" prefix
        phrase = " ".join(nouns[:2]).strip()
        title = phrase[0].upper() + phrase[1:] if phrase else name
    elif action_txt:
        title = action_txt
    else:
        readable = " ".join(words[:3]).strip()
        title = (readable[0].upper() + readable[1:]) if readable else name

    doc_line = _extract_docstring_first_sentence(code)
    if doc_line:
        summary = doc_line
    else:
        role_desc = {
            "class": {
                "ru": "Структурный блок системы, объединяющий связанные данные и операции.",
                "uk": "Структурний блок системи, що об'єднує пов'язані дані та операції.",
                "en": "Core structural component grouping related state and operations.",
            },
            "method": {
                "ru": "Внутренняя операция, выполняемая внутри своего компонента.",
                "uk": "Внутрішня операція, що виконується всередині свого компонента.",
                "en": "Internal operation executed inside its owning component.",
            },
            "function": {
                "ru": "Самостоятельная операция обработки данных или логики.",
                "uk": "Самостійна операція обробки даних або логіки.",
                "en": "Standalone data or business-logic operation.",
            },
        }.get(entity_type, {"ru": "Элемент архитектуры проекта.", "uk": "Елемент архітектури проєкту.", "en": "Project architecture element."})[use_lang]
        summary = role_desc

    return title, summary


def _classify_subsystem(file_path: str, lang: str) -> tuple[str, str]:
    fp = (file_path or "").replace("\\", "/").lower()
    for hints, labels in _SUBSYSTEM_RULES:
        if any(h in fp for h in hints):
            return labels[lang]
    return {
        "ru": ("Прочие модули проекта", "Вспомогательные элементы и утилиты репозитория."),
        "uk": ("Інші модулі проєкту", "Допоміжні елементи та утиліти репозиторію."),
        "en": ("Other Project Modules", "Supporting utilities and auxiliary components."),
    }[lang]


def build_project_brief(db_path: Path, repo_name: str, lang: str = "ru") -> dict[str, Any]:
    """Generate a structured plain-language architecture passport (.md + JSON) for the active project."""
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()

    subsystems: dict[str, dict[str, Any]] = {}
    node_list: list[tuple[str, dict[str, Any]]] = [(str(nid), dict(attrs)) for nid, attrs in graph.nodes(data=True)]

    for nid, attrs in node_list:
        sub_title, sub_desc = _classify_subsystem(str(attrs.get("file_path", "")), use_lang)
        bucket = subsystems.setdefault(
            sub_title,
            {"title": sub_title, "description": sub_desc, "count": 0, "top_items": []},
        )
        bucket["count"] += 1
        htitle, _ = humanize_node(attrs, use_lang)
        bucket["top_items"].append((float(attrs.get("pagerank", 0.0)), htitle, str(attrs.get("qualified_name", nid))))

    sub_rows = []
    for bucket in sorted(subsystems.values(), key=lambda b: -b["count"]):
        bucket["top_items"].sort(key=lambda x: -x[0])
        seen: list[str] = []
        for _, ht, _ in bucket["top_items"]:
            if ht not in seen:
                seen.append(ht)
            if len(seen) >= 4:
                break
        sub_rows.append(
            {
                "title": bucket["title"],
                "description": bucket["description"],
                "count": bucket["count"],
                "highlights": seen,
            }
        )

    # Top critical hubs by PageRank (risk zones)
    ranked = sorted(node_list, key=lambda x: -float(x[1].get("pagerank", 0.0)))
    core_hubs = []
    for nid, attrs in ranked[:6]:
        htitle, hsum = humanize_node(attrs, use_lang)
        core_hubs.append(
            {
                "node_id": nid,
                "human_title": htitle,
                "summary": hsum,
                "technical_name": str(attrs.get("qualified_name", nid)),
                "file_path": str(attrs.get("file_path", "")),
                "pagerank": round(float(attrs.get("pagerank", 0.0)), 4),
                "in_degree": int(graph.in_degree(nid)),
                "out_degree": int(graph.out_degree(nid)),
            }
        )

    # Entry points (high out_degree, zero or minimal in_degree)
    entries = sorted(
        [
            (nid, attrs)
            for nid, attrs in node_list
            if graph.out_degree(nid) >= 2 and graph.in_degree(nid) <= 1
        ],
        key=lambda x: -int(graph.out_degree(x[0])),
    )[:5]
    entry_items = [
        {
            "human_title": humanize_node(attrs, use_lang)[0],
            "technical_name": str(attrs.get("qualified_name", nid)),
            "calls_out": int(graph.out_degree(nid)),
        }
        for nid, attrs in entries
    ]

    # Build clean Markdown passport
    headings = {
        "ru": {
            "h1": f"Архитектурный паспорт проекта: {repo_name}",
            "stats": f"Всего элементов: {graph.number_of_nodes()} · Связей: {graph.number_of_edges()} · Подсистем: {len(sub_rows)}",
            "h_sub": "1. Из каких подсистем состоит проект",
            "h_entry": "2. Главные точки входа (с чего запускаются процессы)",
            "h_hubs": "3. Ключевые узлы и зоны риска (максимальное влияние)",
        },
        "uk": {
            "h1": f"Архітектурний паспорт проєкту: {repo_name}",
            "stats": f"Усього елементів: {graph.number_of_nodes()} · Зв'язків: {graph.number_of_edges()} · Підсистем: {len(sub_rows)}",
            "h_sub": "1. З яких підсистем складається проєкт",
            "h_entry": "2. Головні точки входу (з чого запускаються процеси)",
            "h_hubs": "3. Ключові вузли та зони ризику (максимальний вплив)",
        },
        "en": {
            "h1": f"Architecture Brief: {repo_name}",
            "stats": f"Total components: {graph.number_of_nodes()} · Dependencies: {graph.number_of_edges()} · Subsystems: {len(sub_rows)}",
            "h_sub": "1. Core Subsystems",
            "h_entry": "2. Primary Entry Points",
            "h_hubs": "3. Critical Hubs & High-Impact Risk Zones",
        },
    }[use_lang]

    md_lines = [f"# {headings['h1']}", "", headings["stats"], "", f"## {headings['h_sub']}"]
    for sr in sub_rows:
        md_lines.append(f"- **{sr['title']}** ({sr['count']}): {sr['description']}")
        if sr["highlights"]:
            md_lines.append(f"  - Ключевое: {', '.join(sr['highlights'])}")

    md_lines.extend(["", f"## {headings['h_entry']}"])
    for ent in entry_items:
        md_lines.append(f"- **{ent['human_title']}** (`{ent['technical_name']}`, исх. связей: {ent['calls_out']})")

    md_lines.extend(["", f"## {headings['h_hubs']}"])
    for hub in core_hubs:
        md_lines.append(
            f"- **{hub['human_title']}** (`{hub['technical_name']}` · вх: {hub['in_degree']}, исх: {hub['out_degree']}) — {hub['summary']}"
        )

    mermaid_data = build_mermaid_diagram(db_path=db_path, repo_name=repo_name, lang=use_lang, max_nodes=22, mode="human")

    from graphrag_analyzer.retrieval.flow import extract_top_execution_flows

    top_flows = extract_top_execution_flows(db_path=db_path, lang=use_lang, max_flows=8)
    if top_flows:
        flow_heading = {
            "ru": "4. Ключевые цепочки выполнения (Execution Flows)",
            "uk": "4. Ключові ланцюжки виконання (Execution Flows)",
            "en": "4. Key Execution Flows",
        }[use_lang]
        md_lines.extend(["", f"## {flow_heading}"])
        for fl in top_flows:
            chain_str = " → ".join(s["human_title"] for s in fl["steps"][:5])
            md_lines.append(f"- **{fl['title']}**: {chain_str}")

    md_lines.extend(["", "```mermaid", mermaid_data["mermaid"], "```"])

    return {
        "repo_name": repo_name,
        "lang": use_lang,
        "title": headings["h1"],
        "stats": headings["stats"],
        "subsystems": sub_rows,
        "entry_points": entry_items,
        "core_hubs": core_hubs,
        "top_flows": top_flows,
        "mermaid": mermaid_data["mermaid"],
        "markdown": "\n".join(md_lines),
    }


def _sanitize_mermaid_label(text: str, max_len: int = 44) -> str:
    cleaned = re.sub(r'["`\[\]{}()<>|;#]', " ", str(text or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 1].rstrip() + "…"
    return cleaned or "Node"


def build_mermaid_diagram(
    db_path: Path,
    repo_name: str,
    lang: str = "ru",
    max_nodes: int = 24,
    mode: str = "human",
) -> dict[str, Any]:
    """Generate a valid Mermaid flowchart TD diagram of the project's top architecture nodes."""
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    use_mode = "code" if mode == "code" else "human"
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()

    node_list = [(str(nid), dict(attrs)) for nid, attrs in graph.nodes(data=True)]
    node_list.sort(key=lambda x: (-float(x[1].get("pagerank", 0.0)), x[0]))
    selected = node_list[: max(4, min(max_nodes, 60))]
    selected_ids = {nid for nid, _ in selected}

    id_map: dict[str, str] = {}
    subgroups: dict[str, list[tuple[str, str, str]]] = {}

    for idx, (nid, attrs) in enumerate(selected):
        mid = f"N{idx}"
        id_map[nid] = mid
        sub_title, _ = _classify_subsystem(str(attrs.get("file_path", "")), use_lang)
        if use_mode == "code":
            raw_lbl = str(attrs.get("qualified_name", "") or attrs.get("name", nid))
        else:
            raw_lbl, _ = humanize_node(attrs, use_lang)
        etype = str(attrs.get("entity_type", "unknown"))
        subgroups.setdefault(sub_title, []).append((mid, _sanitize_mermaid_label(raw_lbl), etype))

    lines: list[str] = [f"%% GraphRAG Architecture Diagram: {repo_name}", "flowchart TD"]
    for s_idx, (sub_title, items) in enumerate(subgroups.items()):
        safe_sub = _sanitize_mermaid_label(sub_title, max_len=48)
        lines.append(f'  subgraph SG{s_idx}["{safe_sub}"]')
        for mid, lbl, etype in items:
            if etype == "class":
                lines.append(f'    {mid}[["{lbl}"]]')
            else:
                lines.append(f'    {mid}["{lbl}"]')
        lines.append("  end")

    edge_count = 0
    seen_edges: set[tuple[str, str, str]] = set()
    for u, v, attrs in graph.edges(data=True):
        su, sv = str(u), str(v)
        if su not in selected_ids or sv not in selected_ids or su == sv:
            continue
        etype = str(attrs.get("edge_type", "calls"))
        if etype == "contains":
            continue
        key = (id_map[su], id_map[sv], etype)
        if key in seen_edges:
            continue
        seen_edges.add(key)
        arrow = "-.->" if etype == "inherits" else "-->"
        lines.append(f"  {id_map[su]} {arrow} {id_map[sv]}")
        edge_count += 1
        if edge_count >= 60:
            break

    return {
        "repo_name": repo_name,
        "lang": use_lang,
        "mode": use_mode,
        "node_count": len(selected),
        "edge_count": edge_count,
        "mermaid": "\n".join(lines),
    }


def build_llm_context_pack(
    db_path: Path,
    repo_name: str,
    lang: str = "ru",
    max_nodes: int = 35,
    exclude_tests: bool = True,
) -> dict[str, Any]:
    """Pack a Repomix-style compressed Markdown bundle of the most central code entities for ChatGPT/Claude."""
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()

    all_nodes = [(str(nid), dict(attrs)) for nid, attrs in graph.nodes(data=True)]
    total_chars = sum(len(str(a.get("code", ""))) for _, a in all_nodes)

    filtered = []
    for nid, attrs in all_nodes:
        fp = str(attrs.get("file_path", "")).replace("\\", "/").lower()
        if exclude_tests and (fp.startswith("tests/") or "/tests/" in fp or fp.startswith("diploma/")):
            continue
        filtered.append((nid, attrs))
    if not filtered:
        filtered = all_nodes

    filtered.sort(key=lambda x: (-float(x[1].get("pagerank", 0.0)), x[0]))
    chosen = filtered[: max(5, min(max_nodes, 120))]

    mermaid = build_mermaid_diagram(db_path=db_path, repo_name=repo_name, lang=use_lang, max_nodes=20, mode="code")

    lines = [
        f"# GraphRAG Compressed Context Pack: {repo_name}",
        "",
        f"- **Included key entities:** {len(chosen)} / {len(all_nodes)} (ranked by PageRank)",
        f"- **Graph edges:** {graph.number_of_edges()}",
        "",
        "## Architecture Map (Mermaid)",
        "```mermaid",
        mermaid["mermaid"],
        "```",
        "",
        "## Key Code Entities",
        "",
    ]

    for nid, attrs in chosen:
        qname = str(attrs.get("qualified_name", nid))
        etype = str(attrs.get("entity_type", "unknown"))
        fp = str(attrs.get("file_path", ""))
        lineno = int(attrs.get("lineno", 0))
        pr = float(attrs.get("pagerank", 0.0))
        code = str(attrs.get("code", "")).strip()
        if len(code) > 2200:
            code = code[:2200] + "\n# ... [truncated for token budget]"
        lines.append(f"### `{qname}` ({etype} · `{fp}:{lineno}` · PR={pr:.4f})")
        lines.append("```python")
        lines.append(code)
        lines.append("```")
        lines.append("")

    pack_md = "\n".join(lines)
    pack_chars = len(pack_md)
    est_tokens = max(1, round(pack_chars / 4))
    ratio = round(total_chars / max(1, pack_chars), 2) if total_chars > 0 else 1.0

    return {
        "repo_name": repo_name,
        "lang": use_lang,
        "included_nodes": len(chosen),
        "total_nodes": len(all_nodes),
        "total_chars": total_chars,
        "pack_chars": pack_chars,
        "estimated_tokens": est_tokens,
        "compression_ratio": ratio,
        "markdown": pack_md,
    }
