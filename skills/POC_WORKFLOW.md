# Main Project and POC Workflow

Use this workflow to experiment without changing the psAIAssistant application, while keeping both the application and proof-of-concept work in the same Git repository.

## Folder boundaries

- Treat the repository root (`backend/`, `frontend/`, and the root Compose file) as the main application.
- Keep experiments under `poc/<poc-name>/`. Start with the [`poc/README.md`](../poc/README.md) instructions.
- Keep POC source, dependencies, configuration examples, and run instructions inside its own folder. Do not edit or replace main application files to make a POC run.
- If a POC needs application code, copy only the minimum required files into the POC and record where they came from. Do not create symlinks or modify main files as a shortcut.
- Promote a successful POC into the main application only as a separate, intentional change, with its own review and tests.

## Running a POC safely

- Give the POC its own Compose file and use an explicit Compose project name. Do not run POC services with the main `docker-compose.yml`.
- Use distinct host ports, container/service names where needed, and named volumes so the POC cannot collide with or overwrite main application data.
- Keep local credentials in a POC-local `.env` file. Commit only a placeholder `.env.example`; never commit `.env`, tokens, passwords, or real customer data.
- Use synthetic/test data and avoid connecting an experiment to production services or databases.
- From the repository root, start and stop a POC with its own Compose file, for example:

  ```powershell
  docker compose -f .\poc\<poc-name>\docker-compose.yml -p psaassistant-poc up --build
  docker compose -f .\poc\<poc-name>\docker-compose.yml -p psaassistant-poc down
  ```

  Replace `<poc-name>` with the actual folder name. Do not add `-v` to `down` unless you intentionally want to delete that POC's data.

## Keeping both in Git

Keep the main application and `poc/` inside the same repository unless a separate repository is explicitly required. Git tracks both folders; use branches and commits to keep experimental changes reviewable.

Before staging or pushing:

1. Check the repository root and current branch with `git rev-parse --show-toplevel` and `git status --short --branch`.
2. Review the exact files to stage. Never use `git add .` without first checking for local configuration and generated files.
3. Confirm no secrets or local state are staged:

   ```powershell
   git diff --cached --name-only
   git diff --cached -- .env
   ```

4. Commit the intended main and POC files, then push the current branch to the configured remote:

   ```powershell
   git add <main-project-paths> .\poc\<poc-name>
   git diff --cached --name-only
   git commit -m "Describe the main and POC changes"
   git push -u origin <branch-name>
   ```

   Replace the placeholders with reviewed paths and the actual branch. Do not stage `.env` files.

If Git reports that the folder is not a repository or that no remote is configured, stop and configure the intended repository/remote first. Do not initialize a new repository or push to an assumed remote.

## Completion checklist

- [ ] Main application files were not changed just to run the POC.
- [ ] POC has its own instructions, dependencies, configuration, and runtime resources.
- [ ] POC ports and data volumes are isolated from the main Compose project.
- [ ] Only safe example configuration is tracked; local secrets and data remain ignored.
- [ ] Git status and staged file list were reviewed before commit and push.
- [ ] Main and POC changes are committed and pushed to the intended remote.
