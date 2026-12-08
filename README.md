# psAIAssistant
FastAPI + SQLAlchemy + Alembic + PostgreSQL + Redis/Celery + React (Vite) + Docker.

## Run
1. `cp .env.example .env`; set a private `ADMIN_API_KEY`. Set ANTHROPIC_API_KEY (optional: EMBED_API_KEY, WA_TOKEN, WA_PHONE_ID).
2. `docker compose up --build`, open http://localhost:8080 and enter the `ADMIN_API_KEY` value from your local `.env`.
3. Upload a price-list PDF, then try the assistant tab.
4. WhatsApp: point the Meta Cloud API webhook to `https://<domain>/webhook/whatsapp` with WA_VERIFY_TOKEN.
5. In Enquiries, open a lead to schedule a service, appointment, or payment follow-up. The existing Celery scheduler sends due reminders through WhatsApp; configure WhatsApp credentials first. Follow-up due times use the server timezone (Asia/Kolkata in Compose).

For production, set `APP_ENV=production` and use strong deployment-managed values for `ADMIN_API_KEY`, `WA_VERIFY_TOKEN`, `WA_APP_SECRET`, `WA_TOKEN`, `WA_PHONE_ID`, and `POSTGRES_PASSWORD`. Keep the PostgreSQL credentials in `DATABASE_URL` aligned with `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB`. Production startup rejects missing or weak required credentials, mismatched database settings, and SQLite URLs; WhatsApp webhook signatures are required. Keep `.env` private and never commit it.

## Migrating the database
Only `DATABASE_URL` changes. Embeddings are JSON, so no Postgres-only extensions.
- Move data with `pg_dump`/`pg_restore`, set DATABASE_URL, run `alembic upgrade head`.
- Schema changes: `alembic revision --autogenerate -m "msg"` then `alembic upgrade head`.
- Other DBs: install the driver, e.g. `mysql+pymysql://...`.

Logs: `docker compose logs -f`. Times are server-local (TZ=Asia/Kolkata).
