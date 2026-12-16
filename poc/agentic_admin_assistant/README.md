# Agentic Admin Assistant POC

An isolated, read-only proof of concept for an ERP operations assistant. It lets an LLM choose from a small set of explicit tools, inspect their results, and answer with supporting data.

## Scope and safety

- Uses only the synthetic records in `agentic_admin_assistant/tools.py`.
- Does not connect to the application, its database, WhatsApp, or any production service.
- Exposes only read-only tools for low stock, pending orders, and unresolved enquiries.
- Has no tool for changing stock, confirming orders, assigning enquiries, or messaging customers.
- Requires an Anthropic API key and sends the question and synthetic tool results to the Anthropic Messages API.

## Run locally

Requires Python 3.10+ and an Anthropic API key with access to a tool-use-capable model. The POC uses only the Python standard library.

From the repository root, enter the POC directory, set environment variables, and run a question:

```powershell
Set-Location .\poc\agentic_admin_assistant
$env:ANTHROPIC_API_KEY = Read-Host "Anthropic API key"
$env:ANTHROPIC_MODEL = Read-Host "Anthropic model ID"
python -m agentic_admin_assistant --question "What needs attention today?"
```

Omit `--question` to enter questions interactively. To unset the key when finished:

```powershell
Remove-Item Env:ANTHROPIC_API_KEY
Remove-Item Env:ANTHROPIC_MODEL
```

The CLI prints the assistant's response and the exact synthetic tool results it used. It fails explicitly if credentials are missing, the model request fails, or the agent exceeds its tool-call limit.

## View in a browser

From the POC directory, with `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL` set in the same PowerShell session, start the local web UI:

```powershell
python -m agentic_admin_assistant.web
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). The server binds to loopback only; the API key remains on the server and is never sent to the browser. Stop it with `Ctrl+C`. Use the example-question buttons or type a question; each response shows the tool data used.

## Run tests

From the repository root:

```powershell
Set-Location .\poc\agentic_admin_assistant
python -m unittest discover -s tests -v
```

Tests use a fake model client; they do not make network requests or require credentials.

## How it works

`agent.py` sends the question and a fixed tool allowlist to Anthropic. The model may request one or more read-only tools. The POC validates and dispatches each request locally, returns the results to the model, and repeats for at most four tool rounds. The final output includes tool evidence separately from the generated answer.

This is intentionally a prototype, not a production integration. Before promotion, replace the fixture data with narrowly scoped, authenticated application queries; retain server-side authorization and validation; add audit records, rate limits, privacy controls, and approval flows before introducing any write actions.
