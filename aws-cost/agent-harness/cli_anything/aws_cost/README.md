# cli-anything-aws-cost

AWS spend from Cost Explorer, per service and project tag. Read-only. Cached and capped, because AWS charges $0.01 per Cost Explorer request. JSON on every command.

## Install

```bash
pip install git+https://github.com/HKUDS/CLI-Anything.git#subdirectory=aws-cost/agent-harness
```

Python 3.10+. Deps: boto3, click, prompt-toolkit.

## Setup

Any AWS credential the AWS CLI accepts (env, `AWS_PROFILE`, SSO, role). IAM: `ce:GetCostAndUsage`, `sts:GetCallerIdentity`. Activate your `project` tag as a cost allocation tag in the Billing console.

```bash
export AWS_PROFILE=billing-read
cli-anything-aws-cost --json status          # free, no Cost Explorer call
```

Optional `~/.cli-anything-aws-cost/config.json`:

```json
{"max_ce_requests_per_day": 20, "tag_key": "project"}
```

## Commands

```bash
cli-anything-aws-cost --json status
cli-anything-aws-cost --json spend month [--month 2026-11] [--dry-run] [--refresh]
cli-anything-aws-cost --json audit list [--limit 50]     # requests sent
```

No args → REPL.

## Safety

- Cache: complete month forever, open month 6 h.
- Cap per UTC day, checked before every page. Log row written before each request.
- `--dry-run` sends no Cost Explorer request (STS only, free).
- Cache is per account: switching profile never shows another account's totals.
- Any page error → no total, no cache.

## Tests

```bash
cd aws-cost/agent-harness
pip install -e ".[dev]"
python3 -m pytest cli_anything/aws_cost/tests/ -v
CLI_ANYTHING_AWS_COST_LIVE=1 AWS_PROFILE=... python3 -m pytest cli_anything/aws_cost/tests/test_full_e2e.py -v -s   # max $0.02
```

Details: [AWS_COST.md](../../AWS_COST.md), [tests/TEST.md](tests/TEST.md).
