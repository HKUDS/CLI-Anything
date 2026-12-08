# cli-anything-devfinance

Am I making money, which project makes it, how many months of cash are left, what's wasting money. Reads the Stripe, Hetzner, Porkbun, AWS, OpenAI, GitHub and Vercel harnesses and adds it up. JSON on every command.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=devfinance/agent-harness
# plus whichever sources you use:
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=stripe/agent-harness
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=hetzner/agent-harness
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=porkbun/agent-harness
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=aws-cost/agent-harness
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=openai-billing/agent-harness
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=github-billing/agent-harness
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=vercel/agent-harness
```

The source harnesses are in open PRs (Stripe #792, Porkbun #793, Hetzner #794, OpenAI #819, GitHub #820, Vercel #821, AWS #822). Until those merge, install them from the PR branches:

```bash
pip install "git+https://github.com/SaitamaCoderVN/CLI-Anything.git@feat/stripe-harness#subdirectory=stripe/agent-harness"
pip install "git+https://github.com/SaitamaCoderVN/CLI-Anything.git@feat/hetzner-harness#subdirectory=hetzner/agent-harness"
pip install "git+https://github.com/SaitamaCoderVN/CLI-Anything.git@feat/porkbun-harness#subdirectory=porkbun/agent-harness"
pip install "git+https://github.com/SaitamaCoderVN/CLI-Anything.git@feat/aws-cost-harness#subdirectory=aws-cost/agent-harness"
pip install "git+https://github.com/SaitamaCoderVN/CLI-Anything.git@feat/openai-billing-harness#subdirectory=openai-billing/agent-harness"
pip install "git+https://github.com/SaitamaCoderVN/CLI-Anything.git@feat/github-billing-harness#subdirectory=github-billing/agent-harness"
pip install "git+https://github.com/SaitamaCoderVN/CLI-Anything.git@feat/vercel-harness#subdirectory=vercel/agent-harness"
```

Python 3.10+. Deps: click, prompt-toolkit. Each source needs its own key (`STRIPE_API_KEY`, `HCLOUD_TOKEN`, `PORKBUN_API_KEY` + `PORKBUN_SECRET_API_KEY`, AWS credentials, `OPENAI_ADMIN_KEY`, `GITHUB_TOKEN`, `VERCEL_TOKEN`). Devfinance stores none.

## Setup

```bash
mkdir -p ~/.cli-anything-devfinance
cat > ~/.cli-anything-devfinance/config.json <<'JSON'
{"base_currency": "USD", "fx": {"EUR": "1.08"}, "cash": {"amount": "12000", "currency": "USD"},
 "sources": ["stripe", "hetzner", "porkbun", "aws", "openai", "github", "vercel"],
 "github": {"org": "my-org"}, "stripe_live": true,
 "projects": {"myapp": {"porkbun": ["domain:myapp.com"]}}}
JSON
cli-anything-devfinance --json sources
```

`sources` default: stripe, hetzner, porkbun. Add the spend harnesses you use. `projects` maps ids to your project names (see `report project`). `stripe_live: true` when `STRIPE_API_KEY` is a live key: the Stripe CLI refuses a live key without `--live`, and devfinance passes it only on its read (`report mrr`). `fx` is yours to set. 1 EUR = 1.08 USD here. No rate → base totals come back `null` with `missing_fx`, never a guess.

## Use

```bash
cli-anything-devfinance --json pull                # fetch every source, save snapshot
cli-anything-devfinance --json report month        # revenue, spend, net
cli-anything-devfinance --json report project      # revenue, spend, net per project
cli-anything-devfinance --json report burn --months 3
cli-anything-devfinance --json report runway       # months of cash left
cli-anything-devfinance --json find unused         # off-but-billed servers, domains about to renew
```

Run `pull` monthly (cron). Burn and runway average the months you have snapshots for. Months where a source failed, came back partial or wasn't pulled are left out and listed in `incomplete_months`. A billed month not final yet is partial: `pull --month M` once it settles.

## Push spend to Firefly III

```bash
cli-anything-devfinance --json ledger sync --firefly-account 3 --dry-run
cli-anything-devfinance --json ledger sync --firefly-account 3 --yes
```

One withdrawal per spend line, tagged `cli-anything-devfinance`. Needs `cli-anything-firefly-iii` with `FIREFLY_III_BASE_URL` + `FIREFLY_III_PAT`. Reads what's booked in Firefly first: new lines are created, a changed amount updates its transaction, double bookings and lines no longer in the snapshot are listed, never touched. Safe to re-run from any machine.

Refused when the account's currency differs from the lines (`--currency` picks which lines), or when a source failed in the snapshot (`--allow-partial` to write anyway).

## Commands

| Command | Does |
|---|---|
| `sources` | enabled + installed per source, install line |
| `pull [--source S]` | fetch, save snapshot. One source failing doesn't stop the rest. Enabled sources left out by `--source` → snapshot incomplete |
| `pull --month M` | past month: re-fetch billed sources once final, merge into that month's snapshot |
| `report month [--month YYYY-MM]` | totals per currency + base, per source |
| `report project [--month YYYY-MM]` | revenue, spend, net per project. Config map, then vendor tag, then `unassigned` |
| `report burn [--months N]` | average revenue, spend, net |
| `report runway [--months N]` | cash / burn. Needs `cash` in config |
| `find unused` | waste candidates, live |
| `ledger sync --firefly-account ID` | spend → Firefly. `--dry-run`, `--yes`, `--currency`, `--month`, `--allow-partial` |
| `audit list` | local write log |

No args → REPL.

## Honest limits

All 3a numbers are estimates: MRR at list price, server monthly price, domain renewal / 12. Not billed amounts, not advice. See `DEVFINANCE.md`.

## Test

```bash
pip install -e ".[dev]"
pytest cli_anything/devfinance/tests -v
CLI_ANYTHING_DEVFINANCE_LIVE=1 pytest cli_anything/devfinance/tests/test_full_e2e.py -k Live -s   # real siblings + keys
```
