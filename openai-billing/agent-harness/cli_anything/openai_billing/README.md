# cli-anything-openai-billing

OpenAI org costs from the shell, per project and line item. Read-only. JSON on every command.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=openai-billing/agent-harness
```

Python 3.10+. Deps: click, requests, prompt-toolkit.

## Setup

Admin key from https://platform.openai.com/settings/organization/admin-keys. Project keys can't read org costs.

```bash
export OPENAI_ADMIN_KEY=sk-admin-...
cli-anything-openai-billing --json status
```

Key read from env only. Never written to disk.

## Commands

```bash
cli-anything-openai-billing --json status                         # key works
cli-anything-openai-billing --json spend month [--month 2026-11]  # UTC month, default current
```

No args → REPL.

`spend month` → `{"month", "currency", "complete", "estimate", "total", "lines": [{"item", "amount", "project"}]}`. Amounts are decimal strings. `total` = sum of lines.

## Safety

- Any broken reply or failed page → error. No partial total.
- Open month or month closed < 3 days → `complete: false`.

## Tests

```bash
cd openai-billing/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/openai_billing/tests/ -v
OPENAI_ADMIN_KEY=sk-admin-... python3 -m pytest cli_anything/openai_billing/tests/test_full_e2e.py -v -s
```

Details: [OPENAI_BILLING.md](../../OPENAI_BILLING.md), [tests/TEST.md](tests/TEST.md).
