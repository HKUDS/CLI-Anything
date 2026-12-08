# AWS Cost Explorer harness: SOP

## What it wraps

AWS Cost Explorer `GetCostAndUsage` through boto3, endpoint `ce.us-east-1`. Read-only. IAM action: `ce:GetCostAndUsage` (plus `sts:GetCallerIdentity` for `status`).

Phase 3b of [HKUDS/CLI-Anything#791](https://github.com/HKUDS/CLI-Anything/issues/791). Feeds `cli-anything-devfinance`.

## Call

- `TimePeriod`: UTC month, `Start` inclusive, `End` exclusive (`2026-11-01` → `2026-12-01`).
- `Granularity=MONTHLY`, `Metrics=[NetUnblendedCost]` (after discounts, credits, refunds).
- `GroupBy`: `DIMENSION SERVICE` + `TAG <tag_key>`. Tag key from config, default `project`. Must be activated as a cost allocation tag in the Billing console, else every group is `<key>$`.
- Pages: `NextPageToken`. Each page = one request = $0.01.

## Why a guard on a read

AWS charges $0.01 per Cost Explorer request. An agent in a loop can run up a bill on reads alone. `core/guard.py`:

- Cache `~/.cli-anything-aws-cost/cache/<YYYY-MM>-<hash>.json`, keyed by month, account (STS `GetCallerIdentity`, free) and tag key. Switching `AWS_PROFILE` to another account → miss, never the other account's totals. Complete month: forever. Open or `Estimated` month: 6 h. `--refresh` skips it.
- No botocore automatic retries (`total_max_attempts: 1`): each attempt costs $0.01 and must be logged and capped. Throttled → error with `retryable: true`.
- Each page re-reads the clock: a run crossing UTC midnight counts and stamps later pages on the new day.
- Cap: `max_ce_requests_per_day` in `config.json`, default 20, UTC day. Counted from `requests.jsonl`. Checked before every page.
- Log row written and fsynced before each request. Can't write → nothing sent.
- Log unreadable → refused. A lost log would reset the cap.
- One file lock across cache check, cap check, all pages, cache write. Two runs can't both pass the cap.
- `--dry-run`: cache hit, or cap state and price. No Cost Explorer request. Asks STS (free) for the account, so it needs credentials.
- Cap hit mid-pagination, `RequestChangedException`, `InvalidNextTokenException`, any error on a later page → error, no partial total, no cache write. Pages already sent stay counted.

```json
{"max_ce_requests_per_day": 20, "tag_key": "project"}
```

## Output

`spend month` shape shared by every #791 spend harness (`core/spendmodel.py`), plus `aws_estimated`, `tag_key`, `cache`, `requests_sent`:

```json
{"month": "2026-11", "currency": "USD", "complete": true, "estimate": false, "total": "41.20",
 "aws_estimated": false, "tag_key": "project", "requests_sent": 1,
 "cache": {"hit": false, "fetched_at": "2026-12-08T12:00:00+00:00", "final": true},
 "lines": [{"item": "service:Amazon Elastic Compute Cloud - Compute", "amount": "30.10", "project": "myapp"},
           {"item": "service:Amazon Simple Storage Service", "amount": "11.10", "project": null}]}
```

- `item` = `service:<SERVICE>`. `project` = tag value, `<key>$` (untagged) → null.
- Amount strings as AWS sends them (up to 10 dp). `total` = exact sum.
- `complete`: month ended 3+ days ago and no result marked `Estimated`.

## Threat model

Protects one person or agent reading their own AWS bill against a read loop that costs money, a wrong total read as right, and a credential leak.

- Read cost. Cap per UTC day, cache, log before send, fail closed on a bad log. Bound: cap × $0.01 per day per home dir.
- Wrong total. Missing `ResultsByTime` / `Groups` / `Estimated` / metric / unit, a group for another tag key, two currencies, any page error → error, no total.
- Credentials. Standard AWS chain. This CLI never reads, prints or stores them.
- Read-only. No command writes to AWS.

Assumes one home dir per machine and the log only written by this CLI. Hand edits or a deleted log reset the cap. Out of scope: several machines sharing one cap (use a Cost Explorer IAM policy or AWS Budgets for that), custom billing views (each request costs $0.01 per source), forecasts, linked-account split.

## Errors

`{"error", "type", "code", "retryable"}`, exit 1. `retryable: true` on throttling, `LimitExceededException`, network. `GuardError` = cap or bad log, don't retry. `no_credentials` = set up the AWS chain.

## Layout

```
aws-cost/agent-harness/
  AWS_COST.md
  setup.py
  cli_anything/aws_cost/
    aws_cost_cli.py      commands, fetch loop, REPL
    core/guard.py        config, cap, request log, cache, lock
    core/client.py       boto3 calls, error mapping, rows
    core/spendmodel.py   shared spend output (same file in every spend harness)
    utils/repl_skin.py   unmodified plugin copy
    skills/SKILL.md
    tests/
```
