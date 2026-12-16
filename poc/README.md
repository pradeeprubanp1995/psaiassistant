# Proofs of Concept

Keep experimental work in a named subfolder here, for example `poc/<poc-name>/`. The main application stays in the repository root and should remain unchanged while a POC is being explored.

Each POC should be self-contained:

- Add its source and dependencies under its own folder.
- Include a `README.md` with its purpose, setup, run, and cleanup steps.
- Keep local secrets in its own ignored `.env`; commit only `.env.example` with placeholders.
- If using Docker Compose, add a POC-local `docker-compose.yml`, use unique ports and data volumes, and start it with a unique project name. Do not use the root Compose file for POC services.
- Use synthetic data and do not point experiments at production systems.

See [`skills/POC_WORKFLOW.md`](../skills/POC_WORKFLOW.md) for the full isolation and Git workflow.

The [Agentic Admin Assistant POC](./agentic_admin_assistant/README.md) demonstrates a read-only tool-calling agent over synthetic ERP data.

check
