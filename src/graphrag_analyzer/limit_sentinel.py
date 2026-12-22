"""Autonomous LimitSentinel & Resend AdminAlertMailer (Stage 15.44)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from graphrag_analyzer.security_gate import append_audit_event
from graphrag_analyzer.web.auth import AuthManager, get_plan_spec, normalize_plan_id


@dataclass
class SentinelFinding:
    """Single integrity/limit violation detected by LimitSentinel."""

    check: str
    alert_key: str
    failure_type: str
    summary: str
    actual: str
    limit: str
    auto_action: str
    user_id: str = ""
    plan: str = ""
    endpoint: str = ""


class AdminAlertMailer:
    """Critical owner email alerter via Resend with 60-minute per-key cooldown."""

    def __init__(
        self,
        state_path: Path | None = None,
        audit_path: Path | None = None,
        cooldown_sec: int = 3600,
    ) -> None:
        self.state_path = state_path
        self.audit_path = audit_path
        self.cooldown_sec = max(60, int(cooldown_sec))

    def _load_cooldowns(self) -> dict[str, float]:
        if self.state_path and self.state_path.is_file():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {str(k): float(v) for k, v in data.items()}
            except Exception:
                pass
        return {}

    def _save_cooldowns(self, data: dict[str, float]) -> None:
        if self.state_path:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            self.state_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    @staticmethod
    def format_subject(failure_type: str, summary: str) -> str:
        clean_type = (failure_type or "limit_anomaly").strip().replace("!", "")
        clean_summary = (summary or "check details").strip().replace("!", "")
        return f"[CRITICAL][GraphRAG] {clean_type} — {clean_summary}"

    @staticmethod
    def format_body(finding: SentinelFinding, hint: str = "") -> str:
        check_hint = hint or "Проверьте .graphrag/audit.jsonl и статус подписки в /api/auth/me или админ-логах."
        return (
            f"1. Что сломалось: {finding.summary}\n"
            f"2. Контекст: user_id={finding.user_id or '-'} | plan={finding.plan or '-'} | endpoint={finding.endpoint or '-'}\n"
            f"3. Факт vs лимит: факт={finding.actual} | лимит={finding.limit}\n"
            f"4. Авто-действие: {finding.auto_action}\n"
            f"5. Проверка: {check_hint}\n"
        )

    def send_alert(
        self,
        finding: SentinelFinding,
        *,
        hint: str = "",
        dry_run: bool = False,
        now_ts: float | None = None,
        transport: Callable[[dict[str, Any]], bool] | None = None,
    ) -> dict[str, Any]:
        now = float(now_ts if now_ts is not None else time.time())
        if self.audit_path:
            append_audit_event(self.audit_path, f"sentinel_{finding.check}", asdict(finding))

        cooldowns = self._load_cooldowns()
        last_sent = cooldowns.get(finding.alert_key, 0.0)
        if last_sent and (now - last_sent) < self.cooldown_sec:
            return {
                "sent": False,
                "suppressed_by_cooldown": True,
                "alert_key": finding.alert_key,
                "retry_after_sec": int(self.cooldown_sec - (now - last_sent)),
            }

        subject = self.format_subject(finding.failure_type, finding.summary)
        body = self.format_body(finding, hint=hint)
        to_email = os.getenv("ADMIN_ALERT_EMAIL", "").strip()
        from_email = os.getenv("RESEND_FROM_EMAIL", "").strip() or "no-reply@graphrag.app"
        resend_key = os.getenv("RESEND_API_KEY", "").strip()

        if dry_run:
            cooldowns[finding.alert_key] = now
            self._save_cooldowns(cooldowns)
            return {
                "sent": False,
                "dry_run": True,
                "alert_key": finding.alert_key,
                "to": to_email or "dry-run@local",
                "from": from_email,
                "subject": subject,
                "body": body,
            }

        if not to_email or (not resend_key and transport is None):
            return {
                "sent": False,
                "reason": "missing_resend_or_admin_email",
                "alert_key": finding.alert_key,
                "subject": subject,
            }

        payload = {"from": from_email, "to": [to_email], "subject": subject, "text": body}
        ok = False
        if transport is not None:
            ok = bool(transport(payload))
        else:
            try:
                resp = httpx.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {resend_key}", "Content-Type": "application/json"},
                    json=payload,
                    timeout=6.0,
                )
                ok = resp.status_code in (200, 201)
            except httpx.HTTPError:
                ok = False

        if ok:
            cooldowns[finding.alert_key] = now
            self._save_cooldowns(cooldowns)
        return {"sent": ok, "alert_key": finding.alert_key, "subject": subject}


class LimitSentinel:
    """Autonomous 6-point billing/license/budget/clock/loop integrity checker with fail-closed cloud mode."""

    _REQUIRED_BUDGET_KEYS = (
        "input_tokens",
        "output_tokens",
        "thinking_tokens",
        "cache_read_tokens",
        "cache_creation_tokens",
        "retries",
    )

    def __init__(
        self,
        *,
        audit_path: Path | None = None,
        alert_state_path: Path | None = None,
        cooldown_sec: int = 3600,
    ) -> None:
        self.audit_path = audit_path
        self.mailer = AdminAlertMailer(
            state_path=alert_state_path,
            audit_path=audit_path,
            cooldown_sec=cooldown_sec,
        )
        self.cloud_fail_closed = False

    def check_plan_quota_sync(
        self,
        plan: str,
        *,
        max_spaces: int,
        max_storage_bytes: int,
        webhook_rpm: int,
        user_id: str = "",
    ) -> SentinelFinding | None:
        canon = normalize_plan_id(plan)
        expected = get_plan_spec(canon)
        if canon == "free" and (max_spaces != 0 or max_storage_bytes != 0 or webhook_rpm != 0):
            return SentinelFinding(
                check="plan_quota_desync",
                alert_key=f"desync:{user_id or canon}",
                failure_type="Рассинхрон плана и квот",
                summary="Бесплатный план получил ненулевые облачные квоты",
                actual=f"spaces={max_spaces}, bytes={max_storage_bytes}, rpm={webhook_rpm}",
                limit="spaces=0, bytes=0, rpm=0",
                auto_action="Облачная запись переведена в fail-closed (403); локальный режим сохранён",
                user_id=user_id,
                plan=canon,
                endpoint="/api/projects",
            )
        if max_spaces < 0 or max_storage_bytes < 0 or webhook_rpm < 0 or max_spaces > expected["max_spaces"]:
            return SentinelFinding(
                check="plan_quota_desync",
                alert_key=f"desync_bounds:{user_id or canon}",
                failure_type="Рассинхрон плана и квот",
                summary="Квоты не соответствуют каноническому тарифу",
                actual=f"spaces={max_spaces}, bytes={max_storage_bytes}",
                limit=f"spaces<={expected['max_spaces']}, bytes<={expected['max_storage_bytes']}",
                auto_action="Облачные флаги переведены в fail-closed (403)",
                user_id=user_id,
                plan=canon,
                endpoint="/api/projects",
            )
        return None

    @staticmethod
    def _verify_signed_token(token: str, prefix: str, secret: bytes) -> dict[str, Any] | None:
        if not token.startswith(prefix) or "." not in token:
            return None
        body, sig = token[len(prefix) :].rsplit(".", 1)
        expected = hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()[:16]
        if not hmac.compare_digest(sig.lower(), expected.lower()):
            return None
        pad = "=" * ((4 - len(body) % 4) % 4)
        try:
            data = json.loads(base64.urlsafe_b64decode(body + pad).decode("utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def check_license_integrity(
        self,
        *,
        token: str = "",
        secret: str | None = None,
        revoked_at: float | None = None,
        refunded: bool = False,
        chargeback: bool = False,
        now_ts: float | None = None,
        user_id: str = "",
        plan: str = "",
    ) -> SentinelFinding | None:
        now = float(now_ts if now_ts is not None else time.time())
        if revoked_at is not None or refunded or chargeback:
            return SentinelFinding(
                check="invalid_license",
                alert_key=f"license_revoked:{user_id or 'anon'}",
                failure_type="Отозванная лицензия",
                summary="Обнаружена попытка использования отозванной или возвращённой лицензии",
                actual=f"revoked_at={revoked_at}, refunded={refunded}, chargeback={chargeback}",
                limit="revoked_at=None, refunded=False",
                auto_action="Платные облачные флаги отключены (fail-closed 403), локальное ядро работает в Free",
                user_id=user_id,
                plan=plan or "free",
                endpoint="/api/license/activate",
            )
        if token:
            sec = AuthManager._license_secret(secret)
            payload = (
                self._verify_signed_token(token, "GR-LOCAL-", sec)
                or self._verify_signed_token(token, "GR-OFF-", sec)
                or self._verify_signed_token(token, "GR-MANIFEST-", sec)
            )
            if payload is None:
                return SentinelFinding(
                    check="invalid_license",
                    alert_key=f"license_bad_sig:{user_id or 'anon'}",
                    failure_type="Невалидная подпись лицензии",
                    summary="Подпись EntitlementManifest или лицензионного ключа не прошла проверку",
                    actual="invalid_hmac",
                    limit="valid_hmac_sha256",
                    auto_action="Платные облачные функции заблокированы (403)",
                    user_id=user_id,
                    plan=plan or "free",
                    endpoint="/api/license/activate",
                )
            exp = payload.get("expires_at") or payload.get("exp")
            if exp is not None and float(exp) < now:
                return SentinelFinding(
                    check="invalid_license",
                    alert_key=f"license_expired:{user_id or 'anon'}",
                    failure_type="Истёкшая лицензия",
                    summary="Срок действия офлайн-токена или EntitlementManifest истёк",
                    actual=f"exp={exp}",
                    limit=f"exp>={int(now)}",
                    auto_action="Платный доступ приостановлен (403), локальный AST доступен в Free",
                    user_id=user_id,
                    plan=plan or "free",
                    endpoint="/api/license/activate",
                )
        return None

    def check_counter_anomalies(
        self,
        budget_state: dict[str, Any],
        *,
        cloud_usage: int = 0,
        cloud_limit: int = 0,
        enforced_429_403: bool = True,
        user_id: str = "",
        plan: str = "",
    ) -> SentinelFinding | None:
        missing = [k for k in self._REQUIRED_BUDGET_KEYS if k not in budget_state]
        if missing:
            return SentinelFinding(
                check="counter_anomaly",
                alert_key=f"counter_missing:{','.join(missing)}",
                failure_type="Аномалия счётчиков бюджета",
                summary=f"В BudgetGuard отсутствуют обязательные счётчики: {', '.join(missing)}",
                actual=f"missing={missing}",
                limit="all_5_token_types_plus_retries",
                auto_action="Включена мягкая деградация drop-to-light-review",
                user_id=user_id,
                plan=plan,
                endpoint="BudgetGuard",
            )
        numeric_fields = (*self._REQUIRED_BUDGET_KEYS, "calls", "cost_usd", "wasted_spend_usd")
        negatives = [k for k in numeric_fields if float(budget_state.get(k, 0) or 0) < 0]
        if negatives or cloud_usage < 0:
            return SentinelFinding(
                check="counter_anomaly",
                alert_key="counter_negative",
                failure_type="Отрицательный счётчик",
                summary="Обнаружено отрицательное значение usage или токенов",
                actual=f"negatives={negatives}, cloud_usage={cloud_usage}",
                limit="usage >= 0",
                auto_action="Облачный биллинг переведён в fail-closed (429)",
                user_id=user_id,
                plan=plan,
                endpoint="BudgetGuard",
            )
        if cloud_limit >= 0 and cloud_usage > cloud_limit and not enforced_429_403:
            return SentinelFinding(
                check="counter_anomaly",
                alert_key=f"counter_bypass:{user_id or 'global'}",
                failure_type="Превышение квоты без блокировки",
                summary="Использование облака превысило лимит без ответа 403/429",
                actual=f"usage={cloud_usage}",
                limit=f"limit={cloud_limit}",
                auto_action="Принудительный fail-closed (403/429) для облачных операций",
                user_id=user_id,
                plan=plan,
                endpoint="/api/projects",
            )
        return None

    def check_webhook_integrity(
        self,
        *,
        signature_valid: bool = True,
        status_code: int = 200,
        duplicate_bypassed: bool = False,
        event_type: str = "",
        owner_resolved: bool = True,
    ) -> SentinelFinding | None:
        if not signature_valid:
            return SentinelFinding(
                check="webhook_failure",
                alert_key="webhook_bad_sig",
                failure_type="Сбой подписи вебхука Paddle",
                summary="Получен вебхук с невалидной подписью Paddle-Signature",
                actual="signature_valid=False",
                limit="valid_hmac_sha256",
                auto_action="Запрос отклонён (403), изменения плана не применены",
                endpoint="/api/billing/paddle/webhook",
            )
        if status_code >= 500:
            return SentinelFinding(
                check="webhook_failure",
                alert_key=f"webhook_5xx:{status_code}",
                failure_type="Ошибка 5xx вебхука Paddle",
                summary=f"Обработчик вебхука Paddle вернул {status_code}",
                actual=f"status={status_code}",
                limit="status < 500",
                auto_action="Алерт владельцу отправлен, облачный апгрейд приостановлен",
                endpoint="/api/billing/paddle/webhook",
            )
        if duplicate_bypassed or (
            any(k in event_type.lower() for k in ("refund", "adjustment", "chargeback")) and not owner_resolved
        ):
            return SentinelFinding(
                check="webhook_failure",
                alert_key=f"webhook_owner_or_dup:{event_type or 'unknown'}",
                failure_type="Сбой идемпотентности или привязки возврата",
                summary="Не удалось привязать возврат к владельцу или обойдена дедупликация",
                actual=f"dup_bypass={duplicate_bypassed}, owner_resolved={owner_resolved}",
                limit="idempotent=True, owner_resolved=True",
                auto_action="Транзакция помечена для ручной проверки",
                endpoint="/api/billing/paddle/webhook",
            )
        return None

    def check_clock_skew(
        self,
        *,
        now_ts: float | None = None,
        server_utc_ts: float | None = None,
        max_skew_sec: float = 60.0,
    ) -> SentinelFinding | None:
        now = float(now_ts if now_ts is not None else time.time())
        last_audit_ts = 0.0
        if self.audit_path and self.audit_path.is_file():
            try:
                for line in self.audit_path.read_text(encoding="utf-8").splitlines()[-20:]:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    ts_raw = row.get("ts")
                    if isinstance(ts_raw, (int, float)):
                        last_audit_ts = max(last_audit_ts, float(ts_raw))
                    elif isinstance(ts_raw, str):
                        parsed = datetime.fromisoformat(ts_raw.replace("Z", "+00:00")).timestamp()
                        last_audit_ts = max(last_audit_ts, parsed)
            except Exception:
                pass
        ref_ts = max(last_audit_ts, float(server_utc_ts or 0.0))
        if ref_ts > 0.0 and (now + max_skew_sec) < ref_ts:
            return SentinelFinding(
                check="clock_skew",
                alert_key="clock_skew_rollback",
                failure_type="Откат или сдвиг системных часов",
                summary="Локальные часы отстают от последней записи audit.jsonl / UTC сервера",
                actual=f"local={int(now)}",
                limit=f"ref_utc={int(ref_ts)}",
                auto_action="Продление триала и сброс суточных окон заблокированы; локальный AST работает",
                endpoint="clock_guard",
            )
        return None

    def check_loop_and_traffic(
        self,
        *,
        loop_breaker_trips: int = 0,
        webhook_burst_rpm: int = 0,
        webhook_rpm_limit: int = 60,
        wasted_spend_usd: float = 0.0,
        max_wasted_usd: float = 5.0,
    ) -> SentinelFinding | None:
        if loop_breaker_trips > 0 or webhook_burst_rpm > webhook_rpm_limit or wasted_spend_usd > max_wasted_usd:
            return SentinelFinding(
                check="loop_or_traffic_anomaly",
                alert_key="anomaly_loop_traffic",
                failure_type="Аномалия цикла или трафика",
                summary="Сработал Loop-Breaker, превышен RPM вебхуков или скачок wasted_spend",
                actual=f"loops={loop_breaker_trips}, rpm={webhook_burst_rpm}, wasted=${wasted_spend_usd:.2f}",
                limit=f"loops=0, rpm<={webhook_rpm_limit}, wasted<=${max_wasted_usd:.2f}",
                auto_action="Включена деградация drop-to-light-review и троттлинг (429)",
                endpoint="mcp_server / webhook",
            )
        return None

    def evaluate_all(
        self,
        findings: list[SentinelFinding | None],
        *,
        dry_run: bool = False,
        transport: Callable[[dict[str, Any]], bool] | None = None,
    ) -> dict[str, Any]:
        active = [f for f in findings if f is not None]
        self.cloud_fail_closed = len(active) > 0
        alerts = [self.mailer.send_alert(f, dry_run=dry_run, transport=transport) for f in active]
        return {
            "ok": len(active) == 0,
            "cloud_fail_closed": self.cloud_fail_closed,
            "local_offline_allowed": True,
            "violations_count": len(active),
            "violations": [asdict(f) for f in active],
            "alerts": alerts,
        }
