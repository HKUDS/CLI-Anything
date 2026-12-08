"""AWS Cost Explorer GetCostAndUsage, read-only, through boto3.
https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_GetCostAndUsage.html

One month, MONTHLY, metric NetUnblendedCost (after discounts and credits),
GroupBy SERVICE + TAG <tag_key>. Tag group keys come as "<key>$<value>",
"<key>$" when untagged. Endpoint ce.us-east-1. IAM: ce:GetCostAndUsage.
Credentials: the standard AWS chain (env, profile, SSO, role). Never read here.
"""

from __future__ import annotations

from datetime import datetime

from cli_anything.aws_cost.core.spendmodel import SpendError, dec, text

METRIC = "NetUnblendedCost"
REGION = "us-east-1"
MAX_PAGES = 50
RETRYABLE = {"LimitExceededException", "ThrottlingException", "ServiceUnavailableException",
             "InternalServerException"}


def make_ce():
    """No automatic retries: each attempt costs $0.01 and must go through the
    request log and the daily cap. A throttled call fails retryable instead."""
    import boto3
    from botocore.config import Config

    return boto3.client("ce", region_name=REGION, config=Config(retries={"total_max_attempts": 1}))


def make_sts():
    import boto3

    return boto3.client("sts", region_name=REGION)


def call(fn, **kw) -> dict:
    """One boto3 call. botocore errors → SpendError, no credentials in the text."""
    from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError

    try:
        return fn(**kw)
    except ClientError as e:
        err = e.response.get("Error", {})
        code = err.get("Code") or "ClientError"
        raise SpendError(f"AWS {code}: {err.get('Message') or 'no message'}", code=code,
                         retryable=code in RETRYABLE) from None
    except NoCredentialsError:
        raise SpendError("No AWS credentials found. Set AWS_PROFILE or AWS_ACCESS_KEY_ID / "
                         "AWS_SECRET_ACCESS_KEY, or run `aws sso login`.", code="no_credentials") from None
    except BotoCoreError as e:
        raise SpendError(f"AWS call failed: {type(e).__name__}", code="network", retryable=True) from None


def request(start: datetime, end: datetime, tag_key: str, token: str | None) -> dict:
    kw = {"TimePeriod": {"Start": start.strftime("%Y-%m-%d"), "End": end.strftime("%Y-%m-%d")},
          "Granularity": "MONTHLY", "Metrics": [METRIC],
          "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}, {"Type": "TAG", "Key": tag_key}]}
    if token:
        kw["NextPageToken"] = token
    return kw


def to_rows(pages: list[dict], tag_key: str):
    """(item, amount, project, currency) per group, plus whether AWS marked any result Estimated."""
    rows, estimated = [], False
    prefix = f"{tag_key}$"
    for page in pages:
        results = page.get("ResultsByTime")
        if not isinstance(results, list):
            raise SpendError("GetCostAndUsage reply has no ResultsByTime list")
        for r in results:
            if not isinstance(r, dict) or not isinstance(r.get("Groups"), list):
                raise SpendError("ResultsByTime entry has no Groups list")
            if not isinstance(r.get("Estimated"), bool):
                raise SpendError(f"ResultsByTime Estimated is {r.get('Estimated')!r}, not true/false")
            estimated |= r["Estimated"]
            for g in r["Groups"]:
                keys = g.get("Keys") if isinstance(g, dict) else None
                if not isinstance(keys, list) or len(keys) != 2:
                    raise SpendError(f"group Keys is {keys!r}, not [service, tag]")
                service, tag = text(keys[0], "group service"), text(keys[1], "group tag")
                if not tag.startswith(prefix):
                    raise SpendError(f"group tag {tag!r} does not start with {prefix!r}")
                m = (g.get("Metrics") or {}).get(METRIC)
                if not isinstance(m, dict):
                    raise SpendError(f"group {service} has no {METRIC}")
                rows.append((f"service:{service}", dec(m.get("Amount"), f"{METRIC}.Amount"),
                             tag[len(prefix):] or None, text(m.get("Unit"), f"{METRIC}.Unit").upper()))
    return rows, estimated
