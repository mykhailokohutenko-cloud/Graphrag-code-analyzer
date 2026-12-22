from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
_DISPOSABLE_DOMAINS = frozenset(
    {
        "mailinator.com",
        "tempmail.com",
        "10minutemail.com",
        "guerrillamail.com",
        "yopmail.com",
        "trashmail.com",
        "sharklasers.com",
    }
)
_SESSION_TTL_SEC = 14 * 24 * 3600  # 14 days
_VERIFY_CODE_TTL_SEC = 15 * 60  # 15 minutes
_LOGIN_LOCKOUT_THRESHOLD = 5
_LOGIN_LOCKOUT_SEC = 10 * 60  # 10 minutes
_OFFLINE_LICENSE_TTL_SEC = 7 * 24 * 3600  # 7 days
SESSION_COOKIE_NAME = "graphrag_session"

PLAN_ALIASES: dict[str, str] = {
    "pro": "solo_pro",
    "scale": "cloud_freelance",
    "local": "solo_pro",
    "local_lifetime": "solo_pro",
}

_FREE_ENTITLEMENTS: tuple[str, ...] = (
    "hot_loop",
    "gate_loop",
    "cost_per_run",
    "wasted_spend",
    "model_blocklist",
    "audit_log",
    "agent_hint",
    "pack_compress",
    "pagerank",
    "review_profiles",
    "drop_to_light_review",
    "secret_preflight",
)
_SOLO_PRO_ENTITLEMENTS: tuple[str, ...] = _FREE_ENTITLEMENTS + (
    "byok_allowlist",
    "system2_delta_review",
    "git_risk_score",
    "worktree_radar",
    "taint_summary_stitching",
    "idor_check",
    "finops_audit",
    "shape_check",
    "smart_auto_tier",
    "per_dir_rules",
    "pqc_scan",
    "pr_inbox",
    "offline_bundle",
)
_CLOUD_FREELANCE_ENTITLEMENTS: tuple[str, ...] = _SOLO_PRO_ENTITLEMENTS + (
    "untrusted_sandbox",
    "branded_html_cards",
    "interactive_tours",
    "client_reports",
    "lockfile_audit",
    "issue_connectors",
)
_SMALL_TEAM_ENTITLEMENTS: tuple[str, ...] = _CLOUD_FREELANCE_ENTITLEMENTS + (
    "shared_decision_memory",
    "shared_contract_registry",
    "budget_mandate_hierarchy",
    "multi_branch_sync",
    "verification_hook",
)

BILLING_PLANS: list[dict[str, Any]] = [
    {
        "id": "free",
        "name": "Free Local",
        "price_monthly_usd": 0,
        "price_yearly_usd": 0,
        "max_projects": 999999,
        "max_spaces": 0,
        "max_storage_bytes": 0,
        "webhook_rpm": 0,
        "max_ai_audits_month": 5,
        "can_use_byok": False,
        "entitlements": list(_FREE_ENTITLEMENTS),
        "features": [
            "Безлимит локальных репо, веток и worktree (без логина)",
            "Hot Loop (5 плоских MCP-тулзов, budget_tokens, секреты до FTS5)",
            "Gate Loop (SHA-256 инкремент, System 1 AST, drop-to-light-review)",
            "Локальные hash / ollama / local-hf + --offline режим",
        ],
    },
    {
        "id": "solo_pro",
        "name": "Solo Pro",
        "price_monthly_usd": 15,
        "price_yearly_usd": 144,
        "max_projects": 25,
        "max_spaces": 3,
        "max_storage_bytes": 100 * 1024 * 1024,
        "webhook_rpm": 0,
        "max_ai_audits_month": 200,
        "can_use_byok": True,
        "payment_methods": ["Apple Pay", "Google Pay", "Visa / Mastercard"],
        "entitlements": list(_SOLO_PRO_ENTITLEMENTS),
        "features": [
            "Всё из Free + System 2 BYOK дельта-ревью (allowlist хостов)",
            "Git risk-score, радар коллизий worktree и IDOR-чек",
            "FinOps Audit сессий, oasdiff / HAR shape_check, PQC-криптоскан",
            "Opt-in облако: до 3 кросс-репо пространств, бэкап до 100 МБ",
        ],
    },
    {
        "id": "cloud_freelance",
        "name": "Cloud & Freelance",
        "price_monthly_usd": 29,
        "price_yearly_usd": 276,
        "max_projects": 100,
        "max_spaces": 15,
        "max_storage_bytes": 2 * 1024 * 1024 * 1024,
        "webhook_rpm": 60,
        "max_ai_audits_month": 1000,
        "can_use_byok": True,
        "payment_methods": ["Apple Pay", "Google Pay", "Visa / Mastercard"],
        "entitlements": list(_CLOUD_FREELANCE_ENTITLEMENTS),
        "features": [
            "Всё из Solo Pro + UNTRUSTED_SANDBOX для клиентских репо",
            "Брендированные HTML-карты с квитанциями, туры и отчёты заказчику",
            "Коннекторы GitHub / Linear / Jira по токенам пользователя",
            "Opt-in облако: до 15 кросс-репо пространств, артефакты до 2 ГБ",
        ],
    },
    {
        "id": "small_team",
        "name": "Small Team",
        "price_monthly_usd": 29,
        "price_per_seat_usd": 19,
        "max_seats": 10,
        "v2_flag": True,
        "max_projects": 500,
        "max_spaces": 15,
        "max_storage_bytes": 2 * 1024 * 1024 * 1024,
        "webhook_rpm": 120,
        "max_ai_audits_month": 3000,
        "can_use_byok": True,
        "payment_methods": ["Apple Pay", "Google Pay", "Visa / Mastercard"],
        "entitlements": list(_SMALL_TEAM_ENTITLEMENTS),
        "features": [
            "База $29/мес (владелец включён) + $19/место до 10 мест",
            "Общие политики cost-cap, память решений и реестр контрактов",
            "Multi-branch index sync (метаданные без кода) и Verification Hook",
        ],
    },
]


def normalize_plan_id(plan_id: str | None) -> str:
    clean = (plan_id or "free").strip().lower()
    mapped = PLAN_ALIASES.get(clean, clean)
    valid = {p["id"] for p in BILLING_PLANS}
    return mapped if mapped in valid else "free"


def get_visible_billing_plans() -> list[dict[str, Any]]:
    show_team = os.getenv("GRAPHRAG_ENABLE_SMALL_TEAM", "0").strip().lower() in ("1", "true", "yes")
    return [p for p in BILLING_PLANS if not p.get("v2_flag") or show_team]


def get_plan_spec(plan_id: str | None) -> dict[str, Any]:
    norm = normalize_plan_id(plan_id)
    for p in BILLING_PLANS:
        if p["id"] == norm:
            return p
    return BILLING_PLANS[0]


def has_entitlement(plan_id: str | None, feature: str) -> bool:
    spec = get_plan_spec(plan_id)
    return feature in spec.get("entitlements", [])

_AUTH_SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT 'free',
    email_verified INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS email_verifications (
    user_id TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

CREATE TABLE IF NOT EXISTS oauth_accounts (
    provider TEXT NOT NULL,
    provider_sub TEXT NOT NULL,
    user_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (provider, provider_sub),
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_counters (
    user_id TEXT NOT NULL,
    period_ym TEXT NOT NULL,
    ai_audits INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, period_ym),
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS password_resets (
    email TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS login_attempts (
    email TEXT PRIMARY KEY,
    failed_count INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS licenses (
    license_key_hash TEXT PRIMARY KEY,
    user_id TEXT,
    email TEXT NOT NULL,
    plan TEXT NOT NULL DEFAULT 'scale',
    activated_at REAL NOT NULL,
    revoked_at REAL
);

CREATE TABLE IF NOT EXISTS processed_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL,
    processed_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS billing_transactions (
    transaction_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL DEFAULT '',
    user_id TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    plan_id TEXT NOT NULL DEFAULT 'free',
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_billing_tx_customer ON billing_transactions(customer_id);

CREATE TABLE IF NOT EXISTS user_preferences (
    user_id TEXT PRIMARY KEY,
    cost_cap_80_email INTEGER NOT NULL DEFAULT 1,
    marketing_opt_in INTEGER NOT NULL DEFAULT 0,
    telemetry_opt_in INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS personal_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    prefix TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    scopes_json TEXT NOT NULL,
    project_scope TEXT NOT NULL DEFAULT 'all',
    expires_at REAL NOT NULL,
    grace_until REAL,
    last_used_at REAL,
    revoked_at REAL,
    created_at REAL NOT NULL,
    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_pat_user ON personal_tokens(user_id);
"""


class AuthError(ValueError):
    """Raised on invalid credentials, duplicate email, or auth validation failure."""


class AuthConflictError(AuthError):
    """Raised on state conflict such as unlinking the sole auth method (409)."""


@dataclass
class UserRecord:
    id: str
    email: str
    display_name: str
    plan: str
    created_at: float
    email_verified: bool = False

    def to_public_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_password_strength(password: str, email: str = "") -> dict[str, Any]:
    """Evaluate password strength (score 0..4) and individual policy checks."""
    pw = password or ""
    email_prefix = (email or "").split("@", 1)[0].strip().lower()
    checks = {
        "length_8": len(pw) >= 8,
        "length_10": len(pw) >= 10,
        "has_letter": bool(re.search(r"[A-Za-zА-Яа-яЁёІіЇїЄє]", pw)),
        "has_upper": bool(re.search(r"[A-ZА-ЯЁІЇЄ]", pw)),
        "has_digit": bool(re.search(r"\d", pw)),
        "has_special": bool(re.search(r"[^A-Za-z0-9\s]", pw)),
        "not_email": not email_prefix or len(email_prefix) < 3 or email_prefix not in pw.lower(),
    }
    score = sum(
        1
        for k in ("length_10", "has_upper", "has_digit", "has_special")
        if checks[k]
    )
    if not checks["length_8"] or not checks["has_letter"] or not checks["has_digit"]:
        score = min(score, 1)
    labels = {0: "weak", 1: "weak", 2: "fair", 3: "good", 4: "strong"}
    return {"score": score, "label": labels[score], "checks": checks}


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return f"scrypt${salt.hex()}${dk.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, dk_hex = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AuthManager:
    """SQLite-backed user accounts, scrypt password hashing, and HttpOnly session tokens."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(_AUTH_SCHEMA_SQL)
            cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "email_verified" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 0")
            if "terms_accepted_at" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN terms_accepted_at REAL")
            if "has_password" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN has_password INTEGER NOT NULL DEFAULT 1")
            if "totp_enabled" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN totp_enabled INTEGER NOT NULL DEFAULT 0")
            if "session_generation" not in cols:
                conn.execute("ALTER TABLE users ADD COLUMN session_generation INTEGER NOT NULL DEFAULT 1")
            sess_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(sessions)").fetchall()}
            if "session_id" not in sess_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN session_id TEXT NOT NULL DEFAULT ''")
            if "device_label" not in sess_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN device_label TEXT NOT NULL DEFAULT 'Web Browser'")
            if "ip_addr" not in sess_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN ip_addr TEXT NOT NULL DEFAULT ''")
            if "auth_method" not in sess_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN auth_method TEXT NOT NULL DEFAULT 'password'")
            if "last_seen" not in sess_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN last_seen REAL NOT NULL DEFAULT 0")
            if "sudo_until" not in sess_cols:
                conn.execute("ALTER TABLE sessions ADD COLUMN sudo_until REAL NOT NULL DEFAULT 0")
            lic_cols = {str(r["name"]) for r in conn.execute("PRAGMA table_info(licenses)").fetchall()}
            if "revoked_at" not in lic_cols:
                conn.execute("ALTER TABLE licenses ADD COLUMN revoked_at REAL")

    def _create_session(
        self,
        conn: sqlite3.Connection,
        user_id: str,
        *,
        device_label: str = "Web Browser",
        ip_addr: str = "",
        auth_method: str = "password",
    ) -> str:
        raw_token = secrets.token_urlsafe(32)
        now = time.time()
        sid = f"ses-{uuid.uuid4().hex[:12]}"
        conn.execute(
            "INSERT INTO sessions(token_hash, user_id, session_id, device_label, ip_addr, auth_method, last_seen, sudo_until, created_at, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (_hash_token(raw_token), user_id, sid, device_label[:80], ip_addr[:64], auth_method[:24], now, now, now + _SESSION_TTL_SEC),
        )
        return raw_token

    @staticmethod
    def _validate_display_name(display_name: str, fallback_email: str) -> str:
        raw = (display_name or "").strip()
        if not raw:
            return fallback_email.split("@", 1)[0].strip()[:60]
        if len(raw) < 2 or len(raw) > 60:
            raise AuthError("Имя должно содержать от 2 до 60 символов.")
        if re.search(r"(https?://|www\.|[<>]|\x00)", raw, flags=re.IGNORECASE):
            raise AuthError("Имя не должно содержать ссылки или HTML-теги.")
        return raw

    def register(
        self,
        email: str,
        password: str,
        display_name: str = "",
        accept_terms: bool = True,
    ) -> tuple[UserRecord, str]:
        if not accept_terms:
            raise AuthError("Необходимо принять Условия использования и Политику конфиденциальности.")
        norm_email = (email or "").strip().lower()
        if not _EMAIL_RE.match(norm_email) or len(norm_email) > 254:
            raise AuthError("Введите корректный адрес электронной почты.")
        domain = norm_email.split("@", 1)[1]
        if domain in _DISPOSABLE_DOMAINS:
            raise AuthError("Временные/одноразовые почтовые домены не поддерживаются.")
        if not password or len(password) < 8:
            raise AuthError("Пароль должен содержать минимум 8 символов.")
        if len(password) > 128:
            raise AuthError("Пароль слишком длинный.")
        strength = evaluate_password_strength(password, norm_email)
        if not strength["checks"]["has_letter"] or not strength["checks"]["has_digit"]:
            raise AuthError("Пароль должен содержать как минимум буквы и цифры.")
        if not strength["checks"]["not_email"]:
            raise AuthError("Пароль не должен содержать ваш email.")

        name = self._validate_display_name(display_name, norm_email)
        uid = f"usr-{uuid.uuid4().hex[:12]}"
        now = time.time()
        pw_hash = _hash_password(password)

        with self._connect() as conn:
            existing = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
            if existing is not None:
                raise AuthError("Пользователь с таким email уже зарегистрирован.")
            conn.execute(
                "INSERT INTO users(id, email, display_name, password_hash, plan, email_verified, terms_accepted_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (uid, norm_email, name, pw_hash, "free", 0, now, now),
            )
            token = self._create_session(conn, uid)

        return (
            UserRecord(id=uid, email=norm_email, display_name=name, plan="free", created_at=now, email_verified=False),
            token,
        )

    def login(self, email: str, password: str) -> tuple[UserRecord, str]:
        norm_email = (email or "").strip().lower()
        if not norm_email or not password:
            raise AuthError("Укажите email и пароль.")

        now = time.time()
        with self._connect() as conn:
            attempt = conn.execute(
                "SELECT failed_count, locked_until FROM login_attempts WHERE email = ?",
                (norm_email,),
            ).fetchone()
            if attempt is not None and float(attempt["locked_until"]) > now:
                wait_min = max(1, int((float(attempt["locked_until"]) - now + 59) // 60))
                raise AuthError(f"Слишком много неудачных попыток входа. Повторите через {wait_min} мин.")

            row = conn.execute(
                "SELECT id, email, display_name, password_hash, plan, email_verified, created_at FROM users WHERE email = ?",
                (norm_email,),
            ).fetchone()
            if row is None or not _verify_password(password, str(row["password_hash"])):
                failed = (int(attempt["failed_count"]) if attempt is not None else 0) + 1
                locked_until = now + _LOGIN_LOCKOUT_SEC if failed >= _LOGIN_LOCKOUT_THRESHOLD else 0.0
                conn.execute(
                    "INSERT OR REPLACE INTO login_attempts(email, failed_count, locked_until) VALUES (?, ?, ?)",
                    (norm_email, failed, locked_until),
                )
                conn.commit()  # persist counter before raising (context manager rolls back on exceptions)
                if locked_until > now:
                    raise AuthError("Слишком много неудачных попыток входа. Аккаунт временно заблокирован на 10 мин.")
                raise AuthError("Неверный email или пароль.")

            conn.execute("DELETE FROM login_attempts WHERE email = ?", (norm_email,))
            token = self._create_session(conn, str(row["id"]))
            user = UserRecord(
                id=str(row["id"]),
                email=str(row["email"]),
                display_name=str(row["display_name"]),
                plan=str(row["plan"]),
                created_at=float(row["created_at"]),
                email_verified=bool(row["email_verified"]),
            )
        return user, token

    def get_user_by_token(self, token: str | None) -> UserRecord | None:
        if not token:
            return None
        now = time.time()
        th = _hash_token(token)
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT u.id, u.email, u.display_name, u.plan, u.email_verified, u.created_at, s.expires_at
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token_hash = ?
                """,
                (th,),
            ).fetchone()
            if row is None:
                return None
            if float(row["expires_at"]) < now:
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (th,))
                return None
            return UserRecord(
                id=str(row["id"]),
                email=str(row["email"]),
                display_name=str(row["display_name"]),
                plan=str(row["plan"]),
                created_at=float(row["created_at"]),
                email_verified=bool(row["email_verified"]),
            )

    def issue_verification_code(self, user_id: str) -> str:
        """Generate and store a 6-digit email verification code valid for 15 minutes."""
        code = f"{secrets.randbelow(900000) + 100000:06d}"
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO email_verifications(user_id, code_hash, expires_at, attempts)
                VALUES (?, ?, ?, 0)
                """,
                (user_id, _hash_token(code), now + _VERIFY_CODE_TTL_SEC),
            )
        return code

    def verify_email_code(self, user_id: str, code: str) -> bool:
        """Verify 6-digit email code (max 5 attempts) and mark user email_verified=1."""
        clean = (code or "").strip()
        if not re.fullmatch(r"\d{6}", clean):
            raise AuthError("Код подтверждения должен состоять из 6 цифр.")
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT code_hash, expires_at, attempts FROM email_verifications WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                raise AuthError("Код подтверждения не найден. Запросите новый код.")
            if float(row["expires_at"]) < now:
                conn.execute("DELETE FROM email_verifications WHERE user_id = ?", (user_id,))
                raise AuthError("Срок действия кода истёк. Запросите новый код.")
            attempts = int(row["attempts"])
            if attempts >= 5:
                conn.execute("DELETE FROM email_verifications WHERE user_id = ?", (user_id,))
                raise AuthError("Превышено число попыток. Запросите новый код.")
            if not hmac.compare_digest(_hash_token(clean), str(row["code_hash"])):
                conn.execute(
                    "UPDATE email_verifications SET attempts = attempts + 1 WHERE user_id = ?",
                    (user_id,),
                )
                conn.commit()  # persist attempt counter before raising
                raise AuthError("Неверный 6-значный код подтверждения.")
            conn.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user_id,))
            conn.execute("DELETE FROM email_verifications WHERE user_id = ?", (user_id,))
        return True

    def can_use_byok(self, plan_id: str) -> bool:
        return bool(get_plan_spec(plan_id).get("can_use_byok", False))

    def set_user_plan(self, email_or_id: str, plan_id: str) -> bool:
        norm_plan = normalize_plan_id(plan_id)
        target = (email_or_id or "").strip().lower()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE users SET plan = ? WHERE lower(email) = ? OR id = ?",
                (norm_plan, target, email_or_id),
            )
            return cur.rowcount > 0

    def logout(self, token: str | None) -> None:
        if not token:
            return
        with self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))

    def list_plans(self) -> list[dict[str, Any]]:
        return [dict(p) for p in get_visible_billing_plans()]

    def get_plan_max_projects(self, plan_id: str) -> int:
        return int(get_plan_spec(plan_id).get("max_projects", 999999))

    def get_plan_max_ai_audits(self, plan_id: str) -> int:
        return int(get_plan_spec(plan_id).get("max_ai_audits_month", 5))

    def get_cloud_quotas(self, plan_id: str) -> dict[str, int]:
        spec = get_plan_spec(plan_id)
        return {
            "max_spaces": int(spec.get("max_spaces", 0)),
            "max_storage_bytes": int(spec.get("max_storage_bytes", 0)),
            "webhook_rpm": int(spec.get("webhook_rpm", 0)),
        }

    def get_quota_status(self, user_id: str, plan_id: str, projects_used: int) -> dict[str, Any]:
        period_ym = time.strftime("%Y-%m", time.gmtime())
        with self._connect() as conn:
            row = conn.execute(
                "SELECT ai_audits FROM usage_counters WHERE user_id = ? AND period_ym = ?",
                (user_id, period_ym),
            ).fetchone()
        audits_used = int(row["ai_audits"]) if row is not None else 0
        return {
            "plan": plan_id,
            "period": period_ym,
            "projects_used": projects_used,
            "projects_limit": self.get_plan_max_projects(plan_id),
            "ai_audits_used": audits_used,
            "ai_audits_limit": self.get_plan_max_ai_audits(plan_id),
            "can_use_byok": self.can_use_byok(plan_id),
        }

    def consume_ai_audit_quota(self, user_id: str, plan_id: str) -> dict[str, Any]:
        period_ym = time.strftime("%Y-%m", time.gmtime())
        limit = self.get_plan_max_ai_audits(plan_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT ai_audits FROM usage_counters WHERE user_id = ? AND period_ym = ?",
                (user_id, period_ym),
            ).fetchone()
            used = int(row["ai_audits"]) if row is not None else 0
            if used >= limit:
                raise AuthError(
                    f"Исчерпан месячный лимит ИИ-аудитов ({used}/{limit}) для тарифа {plan_id}. "
                    "Обновите тариф до Solo Pro или Cloud & Freelance."
                )
            conn.execute(
                """
                INSERT INTO usage_counters(user_id, period_ym, ai_audits)
                VALUES (?, ?, 1)
                ON CONFLICT(user_id, period_ym) DO UPDATE SET ai_audits = ai_audits + 1
                """,
                (user_id, period_ym),
            )
        return {"used": used + 1, "limit": limit, "period": period_ym}

    def create_password_reset_code(self, email: str) -> str | None:
        norm_email = (email or "").strip().lower()
        if not _EMAIL_RE.match(norm_email):
            raise AuthError("Введите корректный адрес электронной почты.")
        with self._connect() as conn:
            user_row = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
            if user_row is None:
                return None
            code = f"{secrets.randbelow(900000) + 100000:06d}"
            conn.execute(
                "INSERT OR REPLACE INTO password_resets(email, code_hash, expires_at, attempts) VALUES (?, ?, ?, 0)",
                (norm_email, _hash_token(code), time.time() + _VERIFY_CODE_TTL_SEC),
            )
        return code

    def confirm_password_reset(self, email: str, code: str, new_password: str) -> bool:
        norm_email = (email or "").strip().lower()
        clean_code = (code or "").strip()
        if not re.fullmatch(r"\d{6}", clean_code):
            raise AuthError("Код сброса должен состоять из 6 цифр.")
        if not new_password or len(new_password) < 8:
            raise AuthError("Новый пароль должен содержать минимум 8 символов.")
        strength = evaluate_password_strength(new_password, norm_email)
        if not strength["checks"]["has_letter"] or not strength["checks"]["has_digit"]:
            raise AuthError("Новый пароль должен содержать как минимум буквы и цифры.")
        if not strength["checks"]["not_email"]:
            raise AuthError("Новый пароль не должен содержать ваш email.")

        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT code_hash, expires_at, attempts FROM password_resets WHERE email = ?",
                (norm_email,),
            ).fetchone()
            if row is None:
                raise AuthError("Запрос на сброс пароля не найден. Запросите код заново.")
            if float(row["expires_at"]) < now:
                conn.execute("DELETE FROM password_resets WHERE email = ?", (norm_email,))
                raise AuthError("Срок действия кода истёк. Запросите новый код.")
            if int(row["attempts"]) >= 5:
                conn.execute("DELETE FROM password_resets WHERE email = ?", (norm_email,))
                raise AuthError("Превышено число попыток. Запросите новый код.")
            if not hmac.compare_digest(_hash_token(clean_code), str(row["code_hash"])):
                conn.execute("UPDATE password_resets SET attempts = attempts + 1 WHERE email = ?", (norm_email,))
                conn.commit()  # persist attempt counter before raising
                raise AuthError("Неверный 6-значный код сброса пароля.")

            user_row = conn.execute("SELECT id FROM users WHERE email = ?", (norm_email,)).fetchone()
            if user_row is None:
                raise AuthError("Аккаунт не найден.")
            uid = str(user_row["id"])
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (_hash_password(new_password), uid))
            conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
            conn.execute("DELETE FROM password_resets WHERE email = ?", (norm_email,))
            conn.execute("DELETE FROM login_attempts WHERE email = ?", (norm_email,))
        return True

    def update_display_name(self, user_id: str, display_name: str) -> UserRecord:
        raw = (display_name or "").strip()
        if len(raw) < 2 or len(raw) > 60:
            raise AuthError("Имя должно содержать от 2 до 60 символов.")
        if re.search(r"(https?://|www\.|[<>]|\x00)", raw, flags=re.IGNORECASE):
            raise AuthError("Имя не должно содержать ссылки или HTML-теги.")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, email, plan, email_verified, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                raise AuthError("Пользователь не найден.")
            conn.execute("UPDATE users SET display_name = ? WHERE id = ?", (raw, user_id))
            return UserRecord(
                id=str(row["id"]),
                email=str(row["email"]),
                display_name=raw,
                plan=normalize_plan_id(str(row["plan"])),
                created_at=float(row["created_at"]),
                email_verified=bool(row["email_verified"]),
            )

    def change_password(
        self,
        user_id: str,
        current_password: str,
        new_password: str,
        keep_token: str | None = None,
    ) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT email, password_hash FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                raise AuthError("Пользователь не найден.")
            email = str(row["email"])
            pw_hash = str(row["password_hash"] or "")
            if pw_hash and not pw_hash.startswith("oauth:") and not _verify_password(current_password, pw_hash):
                raise AuthError("Текущий пароль указан неверно.")
            if not new_password or len(new_password) < 8:
                raise AuthError("Новый пароль должен содержать минимум 8 символов.")
            if len(new_password) > 128:
                raise AuthError("Новый пароль слишком длинный.")
            strength = evaluate_password_strength(new_password, email)
            if not strength["checks"]["has_letter"] or not strength["checks"]["has_digit"]:
                raise AuthError("Новый пароль должен содержать как минимум буквы и цифры.")
            if not strength["checks"]["not_email"]:
                raise AuthError("Новый пароль не должен содержать ваш email.")
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (_hash_password(new_password), user_id))
            if keep_token:
                conn.execute(
                    "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                    (user_id, _hash_token(keep_token)),
                )
            else:
                conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        return True

    def delete_account(self, user_id: str, confirm_email: str) -> bool:
        clean_email = (confirm_email or "").strip().lower()
        with self._connect() as conn:
            row = conn.execute("SELECT email FROM users WHERE id = ?", (user_id,)).fetchone()
            if row is None:
                raise AuthError("Пользователь не найден.")
            if str(row["email"]).lower() != clean_email:
                raise AuthError("Введённый email не совпадает с email аккаунта.")
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
        return True

    def get_auth_methods(self, user_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            u = conn.execute("SELECT has_password, totp_enabled FROM users WHERE id = ?", (user_id,)).fetchone()
            if u is None:
                raise AuthError("Пользователь не найден.")
            rows = conn.execute(
                "SELECT provider FROM oauth_accounts WHERE user_id = ? ORDER BY created_at ASC",
                (user_id,),
            ).fetchall()
            providers = [str(r["provider"]) for r in rows]
            has_pw = bool(u["has_password"])
            count = (1 if has_pw else 0) + len(providers)
            return {
                "has_password": has_pw,
                "oauth_providers": providers,
                "count": count,
                "single_method_locked": count <= 1,
                "totp_enabled": bool(u["totp_enabled"]),
            }

    def unlink_oauth_provider(self, user_id: str, provider: str) -> dict[str, Any]:
        clean = (provider or "").strip().lower()
        with self._connect() as conn:
            u = conn.execute("SELECT has_password FROM users WHERE id = ?", (user_id,)).fetchone()
            if u is None:
                raise AuthError("Пользователь не найден.")
            rows = conn.execute("SELECT provider FROM oauth_accounts WHERE user_id = ?", (user_id,)).fetchall()
            providers = [str(r["provider"]) for r in rows]
            if clean not in providers:
                raise AuthError(f"Провайдер {clean} не привязан к аккаунту.")
            total = (1 if bool(u["has_password"]) else 0) + len(providers)
            if total <= 1:
                raise AuthConflictError("single_method_locked")
            conn.execute("DELETE FROM oauth_accounts WHERE user_id = ? AND provider = ?", (user_id, clean))
        return self.get_auth_methods(user_id)

    def claim_webhook_event(self, event_id: str, event_type: str) -> bool:
        """Record webhook event_id idempotently; returns False if already processed."""
        clean_id = (event_id or "").strip()
        if not clean_id:
            return True
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO processed_events(event_id, event_type, processed_at) VALUES (?, ?, ?)",
                (clean_id, event_type, time.time()),
            )
            return cur.rowcount > 0

    @staticmethod
    def _license_secret(secret: str | None = None) -> bytes:
        raw = (secret if secret is not None else os.getenv("GRAPHRAG_LICENSE_SECRET", "")).strip()
        if not raw:
            if os.getenv("GRAPHRAG_CLOUD_MODE", "0").strip() == "1":
                raise AuthError("GRAPHRAG_LICENSE_SECRET не настроен на сервере.")
            raw = "graphrag-dev-local-license-secret"
        return raw.encode("utf-8")

    @classmethod
    def generate_license_key(cls, email: str, plan: str = "solo_pro", secret: str | None = None) -> str:
        """Generate an HMAC-SHA256 signed license key: GR-LOCAL-<b64>.<sig16>."""
        canon = normalize_plan_id(plan)
        payload = {"email": (email or "").strip().lower(), "plan": canon, "issued": int(time.time())}
        raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
        sig = hmac.new(cls._license_secret(secret), raw.encode("ascii"), hashlib.sha256).hexdigest()[:16]
        return f"GR-LOCAL-{raw}.{sig}"

    def verify_and_activate_license(
        self,
        license_key: str,
        user_id: str | None = None,
        secret: str | None = None,
    ) -> dict[str, Any]:
        """Verify HMAC-signed license key, upgrade user plan, and issue a 7-day offline token."""
        clean = (license_key or "").strip()
        if not clean.startswith("GR-LOCAL-") or "." not in clean:
            raise AuthError("Неверный формат лицензионного ключа (ожидается GR-LOCAL-...).")
        body, sig = clean[len("GR-LOCAL-") :].rsplit(".", 1)
        expected = hmac.new(self._license_secret(secret), body.encode("ascii"), hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig.lower(), expected.lower()):
            raise AuthError("Недействительная подпись лицензионного ключа.")
        pad = "=" * ((4 - len(body) % 4) % 4)
        try:
            payload = json.loads(base64.urlsafe_b64decode(body + pad).decode("utf-8"))
        except Exception as exc:
            raise AuthError("Повреждённый лицензионный ключ.") from exc

        plan = normalize_plan_id(str(payload.get("plan") or "solo_pro"))
        email = str(payload.get("email") or "").strip().lower()
        now = time.time()
        key_hash = _hash_token(clean)
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT revoked_at FROM licenses WHERE license_key_hash = ?",
                (key_hash,),
            ).fetchone()
            if existing is not None and existing["revoked_at"] is not None:
                raise AuthError("Лицензионный ключ был отозван (refund/chargeback).")
            conn.execute(
                "INSERT OR REPLACE INTO licenses(license_key_hash, user_id, email, plan, activated_at, revoked_at) VALUES (?, ?, ?, ?, ?, NULL)",
                (key_hash, user_id, email, plan, now),
            )
            if user_id:
                conn.execute("UPDATE users SET plan = ? WHERE id = ?", (plan, user_id))
            elif email:
                conn.execute("UPDATE users SET plan = ? WHERE lower(email) = ?", (plan, email))

        offline_exp = int(now + _OFFLINE_LICENSE_TTL_SEC)
        off_body = base64.urlsafe_b64encode(
            json.dumps({"email": email, "plan": plan, "exp": offline_exp}, separators=(",", ":")).encode("utf-8")
        ).decode("ascii").rstrip("=")
        off_sig = hmac.new(self._license_secret(secret), off_body.encode("ascii"), hashlib.sha256).hexdigest()[:16]
        return {
            "ok": True,
            "plan": plan,
            "email": email,
            "offline_token": f"GR-OFF-{off_body}.{off_sig}",
            "offline_expires_at": offline_exp,
        }

    def record_billing_transaction(
        self,
        *,
        transaction_id: str,
        customer_id: str = "",
        user_id: str = "",
        email: str = "",
        plan_id: str = "free",
    ) -> None:
        tx_id = (transaction_id or "").strip()
        if not tx_id:
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO billing_transactions(
                    transaction_id, customer_id, user_id, email, plan_id, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    tx_id,
                    (customer_id or "").strip(),
                    (user_id or "").strip(),
                    (email or "").strip().lower(),
                    normalize_plan_id(plan_id),
                    time.time(),
                ),
            )

    def resolve_transaction_owner(
        self,
        *,
        transaction_id: str = "",
        customer_id: str = "",
    ) -> list[str]:
        """Resolve stored user_id/email for refund/adjustment webhooks lacking custom_data."""
        ids: list[str] = []
        with self._connect() as conn:
            if transaction_id.strip():
                rows = conn.execute(
                    "SELECT user_id, email FROM billing_transactions WHERE transaction_id = ?",
                    (transaction_id.strip(),),
                ).fetchall()
                for r in rows:
                    for val in (str(r["user_id"]), str(r["email"])):
                        if val and val not in ids:
                            ids.append(val)
            if not ids and customer_id.strip():
                rows = conn.execute(
                    "SELECT user_id, email FROM billing_transactions WHERE customer_id = ?",
                    (customer_id.strip(),),
                ).fetchall()
                for r in rows:
                    for val in (str(r["user_id"]), str(r["email"])):
                        if val and val not in ids:
                            ids.append(val)
        return ids

    def revoke_licenses_and_downgrade(self, identifier: str) -> int:
        """Revoke active licenses for user_id or email and downgrade user plan to free."""
        clean = (identifier or "").strip()
        if not clean:
            return 0
        now = time.time()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE licenses SET revoked_at = ? WHERE revoked_at IS NULL AND (user_id = ? OR lower(email) = ?)",
                (now, clean, clean.lower()),
            )
            conn.execute(
                "UPDATE users SET plan = 'free' WHERE id = ? OR lower(email) = ?",
                (clean, clean.lower()),
            )
            return int(cur.rowcount)

    def create_oauth_state(self, provider: str) -> str:
        state = secrets.token_urlsafe(24)
        now = time.time()
        with self._connect() as conn:
            conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now,))
            conn.execute(
                "INSERT INTO oauth_states(state, provider, expires_at) VALUES (?, ?, ?)",
                (state, provider, now + 600),
            )
        return state

    def consume_oauth_state(self, state: str, provider: str) -> bool:
        if not state:
            return False
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT provider, expires_at FROM oauth_states WHERE state = ?",
                (state,),
            ).fetchone()
            conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
            if row is None:
                return False
            return str(row["provider"]) == provider and float(row["expires_at"]) >= now

    def oauth_login_or_create(
        self,
        provider: str,
        provider_sub: str,
        email: str,
        display_name: str = "",
    ) -> tuple[UserRecord, str]:
        norm_email = (email or "").strip().lower()
        if not _EMAIL_RE.match(norm_email):
            raise AuthError("OAuth-провайдер не вернул корректный email.")
        sub = (provider_sub or "").strip()
        if not sub:
            raise AuthError("OAuth-провайдер не вернул идентификатор пользователя.")

        now = time.time()
        name = (display_name or norm_email.split("@", 1)[0]).strip()[:80]

        with self._connect() as conn:
            linked = conn.execute(
                """
                SELECT u.id, u.email, u.display_name, u.plan, u.created_at
                FROM oauth_accounts oa
                JOIN users u ON u.id = oa.user_id
                WHERE oa.provider = ? AND oa.provider_sub = ?
                """,
                (provider, sub),
            ).fetchone()
            if linked is not None:
                uid = str(linked["id"])
                token = self._create_session(conn, uid)
                return (
                    UserRecord(
                        id=uid,
                        email=str(linked["email"]),
                        display_name=str(linked["display_name"]),
                        plan=str(linked["plan"]),
                        created_at=float(linked["created_at"]),
                    ),
                    token,
                )

            existing = conn.execute(
                "SELECT id, email, display_name, plan, created_at FROM users WHERE email = ?",
                (norm_email,),
            ).fetchone()
            if existing is not None:
                uid = str(existing["id"])
                user = UserRecord(
                    id=uid,
                    email=str(existing["email"]),
                    display_name=str(existing["display_name"]),
                    plan=str(existing["plan"]),
                    created_at=float(existing["created_at"]),
                )
            else:
                uid = f"usr-{uuid.uuid4().hex[:12]}"
                random_pw = _hash_password(secrets.token_urlsafe(32))
                conn.execute(
                    "INSERT INTO users(id, email, display_name, password_hash, plan, email_verified, has_password, created_at) "
                    "VALUES (?, ?, ?, ?, ?, 1, 0, ?)",
                    (uid, norm_email, name, random_pw, "free", now),
                )
                user = UserRecord(
                    id=uid,
                    email=norm_email,
                    display_name=name,
                    plan="free",
                    created_at=now,
                    email_verified=True,
                )

            conn.execute(
                "INSERT OR REPLACE INTO oauth_accounts(provider, provider_sub, user_id, created_at) VALUES (?, ?, ?, ?)",
                (provider, sub, uid, now),
            )
            token = self._create_session(conn, uid, auth_method=provider)
        return user, token

    # ── Stage 15.46: Sudo Mode, Sessions, Preferences, PAT & GDPR ────────

    _SUDO_TTL_SEC = 15 * 60
    _ALLOWED_PAT_SCOPES = ("graph:read", "contracts:read", "contracts:write", "memory:sync", "audit:export", "ci:gate")

    def get_sudo_status(self, raw_token: str | None) -> dict[str, Any]:
        if not raw_token:
            return {"sudo_active": False, "sudo_until": 0.0}
        now = time.time()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT sudo_until FROM sessions WHERE token_hash = ? AND expires_at > ?",
                (_hash_token(raw_token), now),
            ).fetchone()
            until = float(row["sudo_until"]) if row is not None else 0.0
            return {"sudo_active": until > now, "sudo_until": until}

    def verify_sudo(self, raw_token: str | None, user_id: str, *, password: str = "", code: str = "") -> dict[str, Any]:
        if not raw_token:
            raise AuthError("Сессия не найдена.")
        now = time.time()
        with self._connect() as conn:
            u = conn.execute(
                "SELECT email, password_hash, has_password FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if u is None:
                raise AuthError("Пользователь не найден.")
            if bool(u["has_password"]) and not code:
                if not password or not _verify_password(password, str(u["password_hash"])):
                    raise AuthError("Неверный пароль для подтверждения защищённого режима.")
            else:
                clean_code = (code or "").strip()
                if not re.fullmatch(r"\d{6}", clean_code):
                    raise AuthError("Введите 6-значный код подтверждения.")
                ev = conn.execute(
                    "SELECT code_hash, expires_at FROM email_verifications WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
                if ev is None or float(ev["expires_at"]) < now or not hmac.compare_digest(_hash_token(clean_code), str(ev["code_hash"])):
                    raise AuthError("Неверный или просроченный 6-значный код.")
            until = now + self._SUDO_TTL_SEC
            conn.execute(
                "UPDATE sessions SET sudo_until = ? WHERE token_hash = ? AND user_id = ?",
                (until, _hash_token(raw_token), user_id),
            )
            return {"sudo_active": True, "sudo_until": until}

    def clear_sudo(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        with self._connect() as conn:
            conn.execute("UPDATE sessions SET sudo_until = 0 WHERE token_hash = ?", (_hash_token(raw_token),))

    def list_sessions(self, user_id: str, current_token: str | None = None) -> list[dict[str, Any]]:
        now = time.time()
        cur_hash = _hash_token(current_token) if current_token else ""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT token_hash, session_id, device_label, ip_addr, auth_method, last_seen, created_at "
                "FROM sessions WHERE user_id = ? AND expires_at > ? ORDER BY created_at DESC",
                (user_id, now),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                th = str(r["token_hash"])
                sid = str(r["session_id"] or th[:12])
                out.append(
                    {
                        "id": sid,
                        "device_label": str(r["device_label"] or "Web Browser"),
                        "ip_addr": str(r["ip_addr"] or "127.0.0.1"),
                        "auth_method": str(r["auth_method"] or "password"),
                        "created_at": float(r["created_at"]),
                        "last_seen": float(r["last_seen"] or r["created_at"]),
                        "is_current": bool(cur_hash and hmac.compare_digest(th, cur_hash)),
                    }
                )
            return out

    def revoke_session(self, user_id: str, session_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM sessions WHERE user_id = ? AND (session_id = ? OR substr(token_hash, 1, 12) = ?)",
                (user_id, session_id, session_id),
            )
            return cur.rowcount > 0

    def revoke_other_sessions(self, user_id: str, current_token: str | None) -> int:
        cur_hash = _hash_token(current_token) if current_token else ""
        with self._connect() as conn:
            conn.execute(
                "UPDATE users SET session_generation = session_generation + 1 WHERE id = ?",
                (user_id,),
            )
            cur = conn.execute(
                "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                (user_id, cur_hash),
            )
            return int(cur.rowcount or 0)

    def get_preferences(self, user_id: str) -> dict[str, Any]:
        dnt_val = os.getenv("DO_NOT_TRACK", "").strip().lower()
        dnt_enforced = dnt_val not in ("", "0", "false")
        offline_enforced = os.getenv("GRAPHRAG_OFFLINE", "").strip().lower() in ("1", "true", "yes")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cost_cap_80_email, marketing_opt_in, telemetry_opt_in FROM user_preferences WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            cost80 = bool(row["cost_cap_80_email"]) if row is not None else True
            mkt = bool(row["marketing_opt_in"]) if row is not None else False
            tel = False if (dnt_enforced or offline_enforced) else (bool(row["telemetry_opt_in"]) if row is not None else False)
        return {
            "security_emails": True,
            "billing_emails": True,
            "cost_cap_80_email": cost80,
            "marketing_opt_in": mkt,
            "telemetry_opt_in": tel,
            "dnt_enforced": dnt_enforced,
            "offline_enforced": offline_enforced,
        }

    def update_preferences(
        self,
        user_id: str,
        *,
        cost_cap_80_email: bool | None = None,
        marketing_opt_in: bool | None = None,
        telemetry_opt_in: bool | None = None,
    ) -> dict[str, Any]:
        cur = self.get_preferences(user_id)
        new_cost80 = cur["cost_cap_80_email"] if cost_cap_80_email is None else bool(cost_cap_80_email)
        new_mkt = cur["marketing_opt_in"] if marketing_opt_in is None else bool(marketing_opt_in)
        new_tel = cur["telemetry_opt_in"] if telemetry_opt_in is None else bool(telemetry_opt_in)
        if cur["dnt_enforced"] or cur["offline_enforced"]:
            new_tel = False
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO user_preferences(user_id, cost_cap_80_email, marketing_opt_in, telemetry_opt_in, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    cost_cap_80_email = excluded.cost_cap_80_email,
                    marketing_opt_in = excluded.marketing_opt_in,
                    telemetry_opt_in = excluded.telemetry_opt_in,
                    updated_at = excluded.updated_at
                """,
                (user_id, int(new_cost80), int(new_mkt), int(new_tel), time.time()),
            )
        return self.get_preferences(user_id)

    def create_personal_token(
        self,
        user_id: str,
        *,
        name: str,
        scopes: list[str] | None = None,
        ttl_days: int = 90,
        project_scope: str = "all",
        kind: str = "cli",
    ) -> dict[str, Any]:
        clean_name = (name or "").strip()[:60]
        if len(clean_name) < 2:
            raise AuthError("Название токена должно содержать минимум 2 символа.")
        valid_scopes = [s for s in (scopes or ["graph:read"]) if s in self._ALLOWED_PAT_SCOPES]
        if not valid_scopes:
            valid_scopes = ["graph:read"]
        days = max(1, min(365, int(ttl_days)))
        now = time.time()
        exp = now + days * 86400
        prefix_kind = "gr_mcp_" if kind == "mcp" else "gr_cli_"
        raw_secret = f"{prefix_kind}{secrets.token_urlsafe(24)}"
        masked = f"{prefix_kind}...{raw_secret[-4:]}"
        tid = f"pat-{uuid.uuid4().hex[:12]}"
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO personal_tokens(id, user_id, name, prefix, token_hash, scopes_json, project_scope, expires_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (tid, user_id, clean_name, masked, _hash_token(raw_secret), json.dumps(valid_scopes), project_scope[:80], exp, now),
            )
        return {
            "id": tid,
            "name": clean_name,
            "prefix": masked,
            "scopes": valid_scopes,
            "project_scope": project_scope[:80],
            "expires_at": exp,
            "status": "active",
            "token": raw_secret,
        }

    def list_personal_tokens(self, user_id: str) -> list[dict[str, Any]]:
        now = time.time()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, prefix, scopes_json, project_scope, expires_at, grace_until, last_used_at, revoked_at, created_at "
                "FROM personal_tokens WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                exp = float(r["expires_at"])
                rev = r["revoked_at"]
                grace = r["grace_until"]
                if rev is not None:
                    status = "revoked"
                elif exp < now:
                    status = "expired"
                elif grace is not None and float(grace) > now:
                    status = "rotating_grace"
                elif (exp - now) <= 7 * 86400:
                    status = "expiring_soon"
                else:
                    status = "active"
                out.append(
                    {
                        "id": str(r["id"]),
                        "name": str(r["name"]),
                        "prefix": str(r["prefix"]),
                        "scopes": json.loads(str(r["scopes_json"] or "[]")),
                        "project_scope": str(r["project_scope"] or "all"),
                        "expires_at": exp,
                        "last_used_at": r["last_used_at"],
                        "status": status,
                        "created_at": float(r["created_at"]),
                    }
                )
            return out

    def revoke_personal_token(self, user_id: str, token_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE personal_tokens SET revoked_at = ? WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                (time.time(), token_id, user_id),
            )
            return cur.rowcount > 0

    def revoke_all_personal_tokens(self, user_id: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE personal_tokens SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (time.time(), user_id),
            )
            return int(cur.rowcount or 0)

    def build_gdpr_export_data(self, user_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            u = conn.execute(
                "SELECT id, email, display_name, plan, email_verified, terms_accepted_at, created_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if u is None:
                raise AuthError("Пользователь не найден.")
            txs = conn.execute(
                "SELECT transaction_id, customer_id, plan_id, updated_at FROM billing_transactions WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            oauths = conn.execute(
                "SELECT provider, created_at FROM oauth_accounts WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        return {
            "account": {
                "id": str(u["id"]),
                "email": str(u["email"]),
                "display_name": str(u["display_name"]),
                "plan": normalize_plan_id(str(u["plan"])),
                "email_verified": bool(u["email_verified"]),
                "terms_accepted_at": u["terms_accepted_at"],
                "created_at": float(u["created_at"]),
                "oauth_providers": [str(o["provider"]) for o in oauths],
            },
            "billing_summary": [
                {
                    "transaction_id": str(t["transaction_id"]),
                    "customer_id": str(t["customer_id"]),
                    "plan_id": str(t["plan_id"]),
                    "updated_at": float(t["updated_at"]),
                }
                for t in txs
            ],
            "preferences": self.get_preferences(user_id),
            "personal_tokens": self.list_personal_tokens(user_id),
        }
