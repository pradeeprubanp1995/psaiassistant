# psAIAssistant Implementation Guide

This guide records the structure and conventions currently used in psAIAssistant. Follow the existing patterns when adding features, and use the production checklist before deploying changes.

## Project overview

psAIAssistant is a WhatsApp business assistant with a FastAPI backend, PostgreSQL database, Redis/Celery background processing, and a React/Vite dashboard. Docker Compose builds and runs the services; Nginx serves the frontend and proxies API and webhook requests.

```text
backend/
  app/                 Application code
  alembic/             Database migration environment and revisions
  requirements.txt     Python dependencies
  Dockerfile           Backend image
frontend/
  src/                 React UI and styles
  package.json         Frontend scripts and dependencies
  vite.config.js       Local development configuration
  nginx.conf           Production static hosting and reverse proxy
  Dockerfile           Frontend build and Nginx image
docker-compose.yml     Local service topology
README.md              Run and database migration instructions
poc/                   Isolated proof-of-concept experiments; see skills/POC_WORKFLOW.md
```

## Existing implementation patterns

### Backend

- Keep application modules under `backend/app/`.
- Define SQLAlchemy 2.x declarative entities and relationships in `app/models.py`; use `Mapped` and `mapped_column`.
- Track each customer conversation as an `Enquiry`; associate every inbound and assistant `Message` with its enquiry. Reuse an open enquiry and start a new one after an enquiry is closed.
- Access the database through the shared engine/session in `app/db.py`. Inject request-scoped sessions into FastAPI handlers with `Depends(get_db)`.
- Add HTTP routes in `app/main.py`. Protect dashboard/admin routes with the existing `admin` dependency. Use Pydantic models for request bodies.
- Enquiry management endpoints are admin-protected: `GET /api/enquiries` lists enquiries with optional status filtering and pagination; `GET /api/enquiries/{id}` returns paginated messages; `PATCH /api/enquiries/{id}` updates status and/or assignee; `POST /api/enquiries/{id}/reply` sends a staff reply for a `needs_human` enquiry.
- Schedule a reminder tied to a lead with `POST /api/enquiries/{id}/followups`; it requires a future due time, a supported kind (`appointment`, `service`, or `payment`), and a WhatsApp message. The enquiry detail endpoint returns that lead's scheduled and sent reminders. Existing customer-level follow-ups remain valid.
- `/api/stats` includes new enquiries, enquiries awaiting human support, pending and overdue follow-ups, converted enquiries, and conversion rate. Follow-ups are sent by the existing Celery beat/worker schedule and are marked sent only after WhatsApp accepts them.
- The AI can hand off an enquiry by setting `needs_human`. While it remains in that status, inbound customer messages are saved without another AI reply. Staff replies use the `agent` message role; map those to the AI provider's `assistant` role when building model history.
- WhatsApp inbound jobs carry the provider's message ID; persist it on the user message and keep it unique to make webhook redeliveries idempotent. Non-text messages are recorded as review placeholders and routed to human follow-up; media files are not downloaded by this flow.
- Put business workflows in `app/service.py`, rather than embedding them in route handlers. Keep provider-specific AI, document retrieval, and WhatsApp calls in `ai.py`, `rag.py`, and `wa.py` respectively.
- The admin ERP assistant uses `app/admin_agent.py` for its bounded, read-only tool allowlist and database queries; `app/ai.py` adapts Anthropic/Groq tool-call protocols. Keep the route admin-protected, record tool names in the audit log, and return the evidence used for the answer. Never add write operations to the assistant tool allowlist; use the existing protected business endpoints for mutations.
- Use `app/tasks.py` for work that should run through Celery/Redis rather than during an HTTP request.
- Read runtime configuration from `app/config.py` (`Settings`, populated from environment variables). Do not hardcode deployment secrets in application code.
- Use SQLAlchemy queries (`select`, `db.scalar`, `db.scalars`) and commit database changes explicitly.

### Database changes

1. Update the SQLAlchemy model in `backend/app/models.py`.
2. Create a new Alembic revision in `backend/alembic/versions/`; do not edit an already-applied revision.
3. Review the generated migration, including `upgrade()` and `downgrade()`.
4. Apply and verify it locally before deploying:

   ```sh
   cd backend
   alembic revision --autogenerate -m "describe change"
   alembic upgrade head
   ```

The current Compose API command runs `alembic upgrade head` before starting Uvicorn. Production rollouts should ensure migrations are applied safely and only once when scaling API replicas.

### Frontend

- Keep React UI code in `frontend/src/`; the app entry point is `main.jsx`, the dashboard is currently in `App.jsx`, and shared styles are in `style.css`.
- Keep the enquiry inbox workflow in `EnquiryInbox.jsx`; it consumes the protected enquiry APIs through the shared API helper passed from `App.jsx`.
- Show the staff reply composer only for persisted `needs_human` enquiries, and surface WhatsApp delivery errors instead of presenting unsent replies as successful.
- Reuse the existing `fetch`-based API pattern in `App.jsx`. Dashboard endpoints use the `/api` prefix; Nginx forwards `/api/` to the backend.
- Keep user-visible failures visible in the UI rather than silently treating failed requests as successful.
- Add required frontend dependencies and scripts to `frontend/package.json`; keep production-only web serving in `nginx.conf` and `frontend/Dockerfile`.

### Background jobs and external services

- Keep WhatsApp HTTP integration in `app/wa.py`, model/provider calls in `app/ai.py`, and scheduled or asynchronous tasks in `app/tasks.py`.
- `send_whatsapp` returns `False` when WhatsApp credentials are unavailable and raises on HTTP failures. Only treat a sent message or follow-up as complete after a successful response.
- Configure external services through environment settings, with local-safe behavior clearly distinguished from production behavior. Compose sets `TZ=Asia/Kolkata` for API, worker, and beat so follow-up due times and task comparisons share a timezone.
- Validate external request payloads and handle provider/network errors explicitly. Do not mark a job complete or a database record as sent unless the external operation succeeded.

### Configuration and Compose

- Add new settings to `backend/app/config.py` and document their names and safe placeholder values in `.env.example`.
- Add a Compose service only when the feature needs a separately managed process or dependency. Keep service networking and exposed ports intentional.
- Keep development-only Vite proxy behavior in `frontend/vite.config.js`; production routing belongs in Nginx.

## Suggested feature workflow

1. Trace the existing user flow and decide whether the feature is synchronous, background, or both.
2. Identify the minimum affected layers: model/migration, business service, API route/schema, background task or integration, and frontend.
3. Implement and verify each layer using the conventions above. Keep provider-specific code behind its existing module boundary.
4. Update `.env.example`, README instructions, and this guide when configuration, operations, or project conventions change.
5. Build and exercise the feature locally before merging or deploying. Include failure cases such as invalid input, unavailable dependencies, and external API errors.

## Local verification

From the project root:

```sh
docker compose up --build
```

The dashboard is served at `http://localhost:8080`; the API health endpoint is `/health`. Run backend tests with `docker compose run --rm api python -m unittest discover -s tests -v`. For frontend-only changes, run `npm run build` from `frontend/`. The frontend currently has no test or lint scripts configured.

## Production readiness checklist

The following are deployment recommendations, not claims that the current project already provides them:

- Set `APP_ENV=production` and strong deployment-managed credentials. Production settings reject default/weak admin, webhook, and PostgreSQL credentials, require the WhatsApp app secret, and ensure the database URL matches Compose PostgreSQL credentials. Development defaults remain local-only.
- Keep `.env` out of source control and never put private keys in frontend code or build variables. The workspace currently contains `.env`; verify repository ignore rules and deployment secret handling before publishing. Share only placeholder values in `.env.example`.
- Configure `WA_APP_SECRET`; webhook signatures are required in production. In development, signature verification is skipped when the setting is empty and a warning is logged.
- The dashboard currently sends an admin API key from the browser. Treat this as a temporary/simple access mechanism, not a substitute for production user authentication, authorization, and key rotation.
- Add readiness checks for dependencies (database and Redis); `/health` currently only returns a basic process response.
- Review migration execution and rollback procedures, backups/restore, persistent volume protection, and deployment ordering before release.
- Confirm HTTPS/TLS, request size limits, webhook verification, logging/monitoring, and provider error handling for the target hosting environment.
- Add and commit dependency lockfiles where appropriate, and build/test the exact images that will be deployed. The current frontend manifest has build/dev scripts but no test/lint scripts; backend requirements use wildcard minor versions.

## Current runtime flow

```text
Browser ──> Nginx ──> FastAPI ──> PostgreSQL
                    ├─> WhatsApp webhook ──> Celery/Redis worker
                    └─> Dashboard API
Celery beat ──> Redis/Celery worker ──> due follow-ups / WhatsApp
FastAPI service ──> AI provider and document retrieval
```

Compose currently defines `db`, `redis`, `api`, `worker`, `beat`, and `web`; PostgreSQL data is stored in the `pgdata` named volume.
