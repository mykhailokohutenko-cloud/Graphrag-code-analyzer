from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

import networkx as nx

from graphrag_analyzer.providers.base import EmbeddingProvider, LLMProvider
from graphrag_analyzer.retrieval.engine import collect_graph_neighborhood, query_repository
from graphrag_analyzer.storage.sqlite_store import SQLiteIndexStore

_TECH_IDENT_RE = re.compile(r"\b[a-zA-Z0-9_]+\.py(?:::[A-Za-z0-9_.]+)?\b")
_SNAKE_RE = re.compile(r"\b[a-z]+(?:_[a-z0-9]+)+\b")

# Domain & action patterns -> (kind, ru_title, ru_desc, uk_title, uk_desc, en_title, en_desc)
_FLOW_PATTERNS: list[tuple[tuple[str, ...], str, dict[str, tuple[str, str]]]] = [
    (
        ("register", "signup", "create_user"),
        "input",
        {
            "ru": ("Регистрация нового пользователя", "Проверка email и пароля, создание учётной записи в системе."),
            "uk": ("Реєстрація нового користувача", "Перевірка email і пароля, створення облікового запису в системі."),
            "en": ("New user registration", "Validates email and password, then creates a new account."),
        },
    ),
    (
        ("login", "signin", "auth", "verify_password", "oauth", "callback"),
        "security",
        {
            "ru": ("Авторизация и проверка доступа", "Подтверждение личности пользователя и выдача защищённой сессии."),
            "uk": ("Авторизація та перевірка доступу", "Підтвердження особи користувача та видача захищеної сесії."),
            "en": ("Authentication & access check", "Verifies user identity and issues a protected session."),
        },
    ),
    (
        ("logout", "revoke"),
        "security",
        {
            "ru": ("Завершение сессии", "Удаление активной сессии и безопасный выход из аккаунта."),
            "uk": ("Завершення сесії", "Видалення активної сесії та безпечний вихід з акаунта."),
            "en": ("Session termination", "Invalidates the active session and signs the user out safely."),
        },
    ),
    (
        ("billing", "checkout", "payment", "stripe", "plan", "quota", "subscription"),
        "logic",
        {
            "ru": ("Обработка тарифа и оплаты", "Проверка активного плана, лимитов и подготовка платёжной операции."),
            "uk": ("Обробка тарифу та оплати", "Перевірка активного плану, лімітів і підготовка платіжної операції."),
            "en": ("Plan & payment handling", "Checks subscription tier, enforces quotas, and prepares checkout."),
        },
    ),
    (
        ("validate", "rate_limit", "security", "safe_extract", "ssrf", "sanitize"),
        "security",
        {
            "ru": ("Проверка безопасности данных", "Фильтрация входных параметров, защита от злоупотреблений и недопустимых данных."),
            "uk": ("Перевірка безпеки даних", "Фільтрація вхідних параметрів, захист від зловживань і некоректних даних."),
            "en": ("Security & input validation", "Filters incoming data and blocks unsafe requests or abuse."),
        },
    ),
    (
        ("parse", "ast", "extract", "clone", "zip", "upload", "project"),
        "input",
        {
            "ru": ("Загрузка и разбор структуры проекта", "Получение исходных материалов и выделение ключевых элементов системы."),
            "uk": ("Завантаження та розбір структури проєкту", "Отримання вихідних матеріалів і виділення ключових елементів системи."),
            "en": ("Project intake & parsing", "Loads project sources and extracts structural components."),
        },
    ),
    (
        ("build_graph", "pagerank", "graph", "impact", "neighborhood"),
        "logic",
        {
            "ru": ("Построение карты связей", "Вычисление взаимосвязей между элементами и определение ключевых узлов."),
            "uk": ("Побудова карти зв'язків", "Обчислення взаємозв'язків між елементами та визначення ключових вузлів."),
            "en": ("Relationship mapping", "Builds dependency links and ranks the most influential components."),
        },
    ),
    (
        ("embed", "vector", "index", "job", "stream", "watch"),
        "logic",
        {
            "ru": ("Индексация и фоновое обновление", "Вычисление смысловых представлений и отслеживание изменений в реальном времени."),
            "uk": ("Індексація та фонове оновлення", "Обчислення смислових представлень і відстеження змін у реальному часі."),
            "en": ("Indexing & background updates", "Computes semantic representations and tracks updates automatically."),
        },
    ),
    (
        ("query", "search", "retrieve", "context", "rank"),
        "logic",
        {
            "ru": ("Поиск и отбор релевантного контекста", "Нахождение наиболее подходящих фрагментов и сжатие лишней информации."),
            "uk": ("Пошук і відбір релевантного контексту", "Знаходження найвідповідніших фрагментів і стиснення зайвої інформації."),
            "en": ("Search & context selection", "Finds the most relevant pieces and compresses noise."),
        },
    ),
    (
        ("save", "store", "upsert", "sqlite", "db", "connect", "load"),
        "storage",
        {
            "ru": ("Работа с хранилищем данных", "Надёжное сохранение или чтение состояния в базе данных."),
            "uk": ("Робота зі сховищем даних", "Надійне збереження або читання стану в базі даних."),
            "en": ("Data storage operation", "Persistently writes or reads state from the database."),
        },
    ),
    (
        ("license", "secret", "redact", "mask", "token", "encrypt", "hmac"),
        "security",
        {
            "ru": ("Защита ключей и лицензий", "Проверка лицензионных ключей и скрытие секретных токенов."),
            "uk": ("Захист ключів і ліцензій", "Перевірка ліцензійних ключів та приховування секретних токенів."),
            "en": ("License & secret protection", "Validates license keys and redacts sensitive secrets."),
        },
    ),
    (
        ("offline", "mode", "config", "setting", "env"),
        "logic",
        {
            "ru": ("Проверка режима и настроек", "Определение параметров среды, оффлайн-режима и конфигурации."),
            "uk": ("Перевірка режиму та налаштувань", "Визначення параметрів середовища, оффлайн-режиму та конфігурації."),
            "en": ("Mode & config check", "Reads environment settings and offline mode flags."),
        },
    ),
    (
        ("support", "chat", "answer", "mcp", "serve", "response", "render"),
        "output",
        {
            "ru": ("Формирование ответа пользователю", "Подготовка итогового результата и передача его в интерфейс или агенту."),
            "uk": ("Формування відповіді користувачу", "Підготовка підсумкового результату та передача його в інтерфейс або агенту."),
            "en": ("Response delivery", "Formats the final outcome and delivers it to the interface or agent."),
        },
    ),
]

_DEFAULT_STEP: dict[str, tuple[str, str]] = {
    "ru": ("Выполнение шага бизнес-логики", "Обработка промежуточного этапа внутри выбранного сценария."),
    "uk": ("Виконання кроку бізнес-логіки", "Обробка проміжного етапу всередині обраного сценарію."),
    "en": ("Business logic step", "Processes an intermediate stage within the requested flow."),
}

_FLOW_TITLE_PREFIX: dict[str, str] = {
    "ru": "Сценарий процесса",
    "uk": "Сценарій процесу",
    "en": "Process flow",
}


def _strip_technical_names(text: str) -> str:
    cleaned = _TECH_IDENT_RE.sub("", text or "")
    cleaned = _SNAKE_RE.sub("", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip(" .,:;-")
    return cleaned


def _order_flow_nodes(graph: nx.DiGraph, node_ids: list[str]) -> list[str]:
    """Order nodes from entry point (fewest in-edges within subgraph) to downstream leaves."""
    sub = graph.subgraph([n for n in node_ids if graph.has_node(n)])
    if sub.number_of_nodes() == 0:
        return []
    ordered: list[str] = []
    remaining = list(sub.nodes())
    while remaining:
        remaining.sort(
            key=lambda n: (
                sum(1 for pred in sub.predecessors(n) if pred in remaining),
                -float(graph.nodes[n].get("pagerank", 0.0)),
            )
        )
        nxt = remaining.pop(0)
        ordered.append(str(nxt))
    return ordered


def _translate_node_to_step(attrs: dict[str, Any], lang: str) -> tuple[str, str, str]:
    """Map a graph node into (kind, plain_title, plain_description) with zero code identifiers."""
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    haystack = " ".join(
        [
            str(attrs.get("name", "")),
            str(attrs.get("qualified_name", "")),
            str(attrs.get("file_path", "")),
            str(attrs.get("code", ""))[:300],
        ]
    ).lower()

    for keywords, kind, translations in _FLOW_PATTERNS:
        if any(k in haystack for k in keywords):
            title, desc = translations[use_lang]
            return kind, title, desc

    title, desc = _DEFAULT_STEP[use_lang]
    return "logic", title, desc


def synthesize_business_flow(
    query: str,
    db_path: Path,
    provider: EmbeddingProvider,
    llm: LLMProvider | None = None,
    lang: str = "ru",
    top_k_seeds: int = 3,
    hops: int = 1,
    max_nodes: int = 7,
) -> dict[str, Any]:
    """Build a plain-language step-by-step business flow without technical class/function/file names."""
    t0 = time.perf_counter()
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"

    res = query_repository(
        query=query,
        db_path=db_path,
        provider=provider,
        llm=None,
        top_k_seeds=top_k_seeds,
        hops=hops,
        max_nodes=max_nodes,
    )

    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()
    seed_ids = [nid for nid, _ in res.seed_nodes]
    candidate_ids = sorted(collect_graph_neighborhood(graph, seed_ids, hops=hops))
    ordered_ids = _order_flow_nodes(graph, res.selected_nodes)

    steps: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    if llm is not None and res.compressed_context.strip():
        lang_label = {"ru": "русском", "uk": "украинском", "en": "English"}[use_lang]
        prompt = (
            f"Объясни бизнес-логику процесса «{query}» на {lang_label} языке в виде 3-6 коротких пронумерованных шагов.\n"
            "СТРОГОЕ ПРАВИЛО: НЕ упоминай названия файлов (.py), классов, функций, переменных или кода. "
            "Пиши только понятным человеческим языком в формате: `1. Название шага — короткое пояснение`.\n\n"
            f"Контекст:\n{res.compressed_context[:6000]}"
        )
        try:
            raw_answer = llm.generate(prompt)
            for line in raw_answer.splitlines():
                m = re.match(r"^\s*\d+[.)]\s*(.+)$", line.strip())
                if not m:
                    continue
                body = _strip_technical_names(m.group(1))
                if not body:
                    continue
                if "—" in body:
                    t_part, d_part = body.split("—", 1)
                elif " - " in body:
                    t_part, d_part = body.split(" - ", 1)
                else:
                    t_part, d_part = body, ""
                steps.append(
                    {
                        "step": len(steps) + 1,
                        "label": t_part.strip(),
                        "description": d_part.strip(),
                        "kind": "logic",
                    }
                )
        except Exception:
            steps = []

    if not steps:
        for nid in ordered_ids:
            attrs = dict(graph.nodes[nid])
            kind, title, desc = _translate_node_to_step(attrs, use_lang)
            if title in seen_titles:
                continue
            seen_titles.add(title)
            steps.append(
                {
                    "step": len(steps) + 1,
                    "label": title,
                    "description": desc,
                    "kind": kind,
                }
            )

    if not steps:
        empty_msg = {
            "ru": ("Сценарий не найден", "Попробуйте сформулировать запрос проще или проиндексируйте проект."),
            "uk": ("Сценарій не знайдено", "Спробуйте сформулювати запит простіше або проіндексуйте проєкт."),
            "en": ("Flow not found", "Try rephrasing the question or indexing the repository first."),
        }[use_lang]
        steps.append({"step": 1, "label": empty_msg[0], "description": empty_msg[1], "kind": "output"})

    return {
        "query": query,
        "title": f"{_FLOW_TITLE_PREFIX[use_lang]}: {query}",
        "steps": steps,
        "selected_nodes": ordered_ids,
        "seed_nodes": res.seed_nodes,
        "candidate_nodes": candidate_ids,
        "elapsed_sec": round(time.perf_counter() - t0, 3),
    }


def extract_top_execution_flows(
    db_path: Path,
    lang: str = "ru",
    max_flows: int = 8,
    max_depth: int = 6,
) -> list[dict[str, Any]]:
    """Pre-compute top call-chain execution flows from primary entry points."""
    use_lang = lang if lang in ("ru", "uk", "en") else "ru"
    store = SQLiteIndexStore(db_path)
    graph = store.load_graph()
    if graph.number_of_nodes() == 0:
        return []

    candidates: list[tuple[str, float]] = []
    for nid, attrs in graph.nodes(data=True):
        fp = str(attrs.get("file_path", "")).replace("\\", "/")
        if fp.startswith("tests/") or "/tests/" in fp:
            continue
        out_d = int(graph.out_degree(nid))
        in_d = int(graph.in_degree(nid))
        if out_d < 2 or in_d > 2:
            continue
        score = out_d * 2.0 + float(attrs.get("pagerank", 0.0)) * 100.0 - in_d
        candidates.append((str(nid), score))

    candidates.sort(key=lambda x: -x[1])
    flows: list[dict[str, Any]] = []
    for entry_id, _ in candidates:
        if len(flows) >= max_flows:
            break
        chain: list[str] = [entry_id]
        visited = {entry_id}
        frontier = [entry_id]
        for _ in range(max_depth):
            next_frontier: list[str] = []
            for cur in frontier:
                nbrs = [
                    str(v)
                    for v in graph.successors(cur)
                    if str(v) not in visited
                    and graph[cur][v].get("edge_type", "calls") in ("calls", "inherits")
                ]
                nbrs.sort(key=lambda v: -float(graph.nodes[v].get("pagerank", 0.0)))
                for v in nbrs[:2]:
                    visited.add(v)
                    chain.append(v)
                    next_frontier.append(v)
                    if len(chain) >= max_depth + 2:
                        break
                if len(chain) >= max_depth + 2:
                    break
            frontier = next_frontier
            if not frontier or len(chain) >= max_depth + 2:
                break

        if len(chain) < 3:
            continue
        steps: list[dict[str, str]] = []
        for cid in chain:
            attrs = dict(graph.nodes[cid])
            _, title, _ = _translate_node_to_step(attrs, use_lang)
            steps.append(
                {
                    "node_id": cid,
                    "human_title": title,
                    "technical_name": str(attrs.get("qualified_name", cid)),
                }
            )
        flows.append(
            {
                "entry_id": entry_id,
                "title": steps[0]["human_title"],
                "node_ids": chain,
                "steps": steps,
            }
        )
    return flows
