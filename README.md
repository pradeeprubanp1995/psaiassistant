# psAIAssistant
FastAPI + SQLAlchemy + Alembic + PostgreSQL + Redis/Celery + React (Vite) + Docker.

## Run
1. `cp .env.example .env`; set private `ADMIN_API_KEY`, `ADMIN_USERNAME`, and `ADMIN_PASSWORD` values. Set ANTHROPIC_API_KEY (optional: EMBED_API_KEY, WA_TOKEN, WA_PHONE_ID).
2. `docker compose up --build`, open http://localhost:8080, then log in as Admin with `ADMIN_USERNAME` and `ADMIN_PASSWORD`. Users can create accounts from the User login screen.
3. Admins can enable or disable user accounts from the Users tab. Existing API-key automation remains compatible for admin endpoints.
4. In Admin > Stock, manage brands/categories, add items manually, or download the Excel template, fill it, and import it. Excel imports add new SKUs and update existing SKUs. PDF imports must contain a delimited table (`|` or tab) with the same headers. Stock supports brand, category, status, and text filters plus Excel export.
5. Users can browse available wholesale stock, add multiple items to a cart, or place a quick order. Placing an order reserves stock; admin confirmation deducts paid quantities from in-hand stock and adds paid quantities to sold stock. Confirmation can apply a profit amount or percentage (never below cost), add free items that also deduct stock, and print a bill. Admin > Orders manages pending, confirmed, rejected, packed, delivered, and cancelled states.
6. Admin > Dashboard shows sold value, average selling price, units sold, active customers, top three customers, and brand-wise sales for the past 15 days.
7. Admin > Reports shows date-filtered sales, stock, brand, order-status, and customer reports with advanced charts. Customer order details support customer, brand, category, status, and minimum-quantity filters. Download the same report as Excel, PDF, or CSV.
8. The ERP AI assistant answers in Tamil, English, or Tanglish. Admin AI uses read-only tools for live stock, pending orders, open enquiries, recent sales, and customer activity, and displays the supporting tool data. It cannot change ERP records. User AI is restricted to public product/stock details and that user's own orders; it cannot disclose reports or another user's data.
9. Users see a brand-wise pie chart based only on their confirmed, packed, and delivered purchases.
10. Admin > Audit shows immutable authentication and ERP change events. Authentication endpoints are rate-limited, responses include security headers, and production configuration rejects weak secrets.
11. WhatsApp: point the Meta Cloud API webhook to `https://<domain>/webhook/whatsapp` with WA_VERIFY_TOKEN.

For production, set `APP_ENV=production` and use strong deployment-managed values for `ADMIN_API_KEY`, `ADMIN_PASSWORD`, `WA_VERIFY_TOKEN`, `WA_APP_SECRET`, `WA_TOKEN`, `WA_PHONE_ID`, and `POSTGRES_PASSWORD`. Keep the PostgreSQL credentials in `DATABASE_URL` aligned with `POSTGRES_USER`, `POSTGRES_PASSWORD`, and `POSTGRES_DB`. Production startup rejects missing or weak required credentials, mismatched database settings, and SQLite URLs; WhatsApp webhook signatures are required. Keep `.env` private and never commit it.

## Migrating the database
Only `DATABASE_URL` changes. Embeddings are JSON, so no Postgres-only extensions.
- Move data with `pg_dump`/`pg_restore`, set DATABASE_URL, run `alembic upgrade head`.
- Schema changes: `alembic revision --autogenerate -m "msg"` then `alembic upgrade head`.
- Other DBs: install the driver, e.g. `mysql+pymysql://...`.

Logs: `docker compose logs -f`. Times are server-local (TZ=Asia/Kolkata).

## Production deployment
1. Copy `.env.example` to `.env`, set `APP_ENV=production`, and provide strong admin/database/WhatsApp values. Set `ADMIN_PHONE` and, when `EMAIL_ENABLED=true`, SMTP values plus `ADMIN_EMAIL`.
2. Run `docker compose build` and `docker compose up -d`. The API applies Alembic migrations before starting; database, Redis, API, and web health checks gate dependent services.
3. Verify `http://<host>:8080` and `http://<host>:8080/api/health` (the latter is proxied to the API).
4. Back up PostgreSQL before deployments:
   `docker compose exec -T db pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" > backup.sql`
5. Restore only into a stopped application:
   `docker compose stop api worker beat web`; `docker compose exec -T db psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" < backup.sql`; then `docker compose start api worker beat web`.
6. Monitor `docker compose ps`, `docker compose logs --tail=200 api worker beat`, and the Admin > Audit/Notifications screens. Keep `.env` private and rotate credentials after any suspected exposure.
