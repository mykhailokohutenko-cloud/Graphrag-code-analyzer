# Продакшен-архитектура, хранение данных и безопасность GraphRAG Code Analyzer

## 1. Где и как хранятся данные
### Режим MVP / VPS (текущая реализация — 0 внешних БД)
- **`workspaces/auth.db` (SQLite WAL):** пользователи (`scrypt` + 16-байтовая соль), сессии (`sha256` токена, TTL 14 дней), привязанные OAuth-аккаунты (`github` / `google`) и CSRF `oauth_states` (TTL 10 мин).
- **`workspaces/projects.json`:** реестр подключённых проектов с полем `owner_id` (строгая изоляция личных проектов от других пользователей).
- **`<project>/index.db` (SQLite WAL + `float32` NumPy BLOBs):** AST-граф, PageRank и векторные эмбеддинги, изолированные по `model_key` и кешированные по `sha256`.

### Масштабирование (500+ пользователей в облаке)
1. **Единая БД:** перенос `auth.db` + `projects.json` + `index.db` в **PostgreSQL + pgvector** (Railway / Supabase / Managed Postgres).
2. **Хранилище архивов и клонов:** **Cloudflare R2 / AWS S3** + фоновые воркеры индексации (Celery / ARQ / Redis).
3. **Reverse Proxy + TLS:** **Caddy** или **Nginx + Let's Encrypt** с обязательным HTTPS.

## 2. Реализованный контур безопасности
- **Пароли и сессии:** `hashlib.scrypt` (`n=16384, r=8, p=1`), сравнение через `hmac.compare_digest`, `HttpOnly` + `SameSite=Lax` cookie (`Secure=True` при `GRAPHRAG_CLOUD_MODE=1`).
- **OAuth 2.0 (GitHub + Google):** одноразовый CSRF `state` с TTL 10 минут; ключи читаются строго из `.env` и никогда не отдаются на фронтенд.
- **Облачная изоляция (`GRAPHRAG_CLOUD_MODE=1`):** полностью блокирует `POST /api/projects/local` и `POST /api/projects/{id}/watch` (`403 Forbidden`), исключая доступ к файловой системе сервера.
- **Квоты тарифов:** жёсткая проверка лимита проектов и облачных квот на бэкенде (`Free Local`: безлимит локально / `0` в облаке, `Solo Pro`: 3 облачных пространства / 100 МБ, `Cloud & Freelance`: 15 пространств / 2 ГБ, `Small Team` v2 flag — см. `BILLING_PLANS` в `web/auth.py`).
- **Rate Limiting:** скользящее окно (`SlidingWindowRateLimiter`) на `/api/auth/login`, `/api/auth/register` и `/api/support/chat` (`429 Too Many Requests` + `Retry-After`).
- **Защита загрузок и сети:**
  - `git clone`: только `https://`, анти-SSRF (блокировка `localhost`, приватных/loopback IP, shell-символов), `--depth 1`, таймаут 120s.
  - `ZIP`: блокировка Zip Slip (`../`), симлинков и zip-бомб (50 МБ / 10 000 файлов).
  - Вложения чата поддержки: проверка расширений, лимитов (1 МБ текст / 5 МБ фото) и magic bytes изображений.
- **XSS и HTTP-заголовки:** `0` использований `innerHTML` во всём JS (контролируется автотестом) + `Content-Security-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Referrer-Policy`.

## 3. Быстрый запуск в Docker (Cloud Mode)
```bash
docker build -t graphrag-analyzer .
docker run -p 8010:8010 --env-file .env -e GRAPHRAG_CLOUD_MODE=1 graphrag-analyzer
```
