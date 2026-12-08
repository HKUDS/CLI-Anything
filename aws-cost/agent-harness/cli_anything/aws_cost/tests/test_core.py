"""Unit tests with fake boto3 clients. No AWS, no credentials, no charges."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError
from click.testing import CliRunner

from cli_anything.aws_cost import aws_cost_cli as cli_mod
from cli_anything.aws_cost.core import guard as g
from cli_anything.aws_cost.core.client import request, to_rows
from cli_anything.aws_cost.core.spendmodel import SpendError

NOW = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)


def group(service, tag, amount, unit="USD"):
    return {"Keys": [service, tag], "Metrics": {"NetUnblendedCost": {"Amount": amount, "Unit": unit}}}


def page(groups, estimated=False, token=None):
    p = {"ResultsByTime": [{"TimePeriod": {"Start": "2026-11-01", "End": "2026-12-01"},
                            "Total": {}, "Groups": groups, "Estimated": estimated}],
         "GroupDefinitions": [{"Type": "DIMENSION", "Key": "SERVICE"}, {"Type": "TAG", "Key": "project"}]}
    if token:
        p["NextPageToken"] = token
    return p


def client_error(code):
    return ClientError({"Error": {"Code": code, "Message": "nope"}}, "GetCostAndUsage")


class FakeCE:
    def __init__(self, home):
        self.replies, self.calls, self.home = [], [], home

    def get_cost_and_usage(self, **kw):
        # The guard writes the log row before the call: check it is already there.
        rows = g.RequestLog(self.home / "requests.jsonl").rows()
        self.calls.append({"kw": kw, "logged_before": len(rows)})
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeSTS:
    def get_caller_identity(self):
        return {"Account": "123456789012", "Arn": "arn:aws:iam::123456789012:user/me"}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLI_ANYTHING_AWS_COST_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def ce(home, monkeypatch):
    fake = FakeCE(home)
    monkeypatch.setattr(cli_mod, "_ce_factory", lambda: fake)
    monkeypatch.setattr(cli_mod, "_sts_factory", lambda: FakeSTS())
    monkeypatch.setattr(cli_mod, "_now", lambda: NOW)
    return fake


def run(*args):
    return CliRunner().invoke(cli_mod.cli, ["--json", *args])


def cap(home, n, tag="project"):
    (home / "config.json").write_text(json.dumps({"max_ce_requests_per_day": n, "tag_key": tag}))


# ── parsing ──────────────────────────────────────────────────────────


def test_request_shape():
    kw = request(datetime(2026, 11, 1), datetime(2026, 12, 1), "project", None)
    assert kw == {"TimePeriod": {"Start": "2026-11-01", "End": "2026-12-01"}, "Granularity": "MONTHLY",
                  "Metrics": ["NetUnblendedCost"],
                  "GroupBy": [{"Type": "DIMENSION", "Key": "SERVICE"}, {"Type": "TAG", "Key": "project"}]}
    assert request(datetime(2026, 11, 1), datetime(2026, 12, 1), "project", "tok")["NextPageToken"] == "tok"


def test_rows_tag_value_and_untagged():
    rows, est = to_rows([page([group("Amazon EC2", "project$myapp", "30.1000000001"),
                               group("Amazon S3", "project$", "11.10")], estimated=True)], "project")
    assert [(r[0], str(r[1]), r[2], r[3]) for r in rows] == [
        ("service:Amazon EC2", "30.1000000001", "myapp", "USD"), ("service:Amazon S3", "11.10", None, "USD")]
    assert est is True


@pytest.mark.parametrize("bad", [
    {"ResultsByTime": None},
    {"ResultsByTime": [{"Groups": [], "Estimated": "no"}]},
    {"ResultsByTime": [{"Estimated": False}]},
    page([{"Keys": ["only one"], "Metrics": {}}]),
    page([group("EC2", "env$prod", "1")]),                          # other tag key
    page([{"Keys": ["EC2", "project$a"], "Metrics": {"UnblendedCost": {"Amount": "1", "Unit": "USD"}}}]),
    page([group("EC2", "project$a", None)]),
    page([group("EC2", "project$a", "1", unit="")]),
])
def test_broken_reply_is_an_error(bad):
    with pytest.raises(SpendError):
        to_rows([bad], "project")


# ── guard ────────────────────────────────────────────────────────────


def test_fetch_logs_before_call_and_caches(ce, home):
    ce.replies += [page([group("EC2", "project$a", "1.50")], token="t2"),
                   page([group("S3", "project$", "0.50")])]
    r = run("spend", "month", "--month", "2026-11")
    out = json.loads(r.output)
    assert r.exit_code == 0, r.output
    assert out["total"] == "2.00" and out["complete"] is True and out["requests_sent"] == 2
    assert out["cache"]["hit"] is False and out["cache"]["final"] is True
    assert [c["logged_before"] for c in ce.calls] == [1, 2]
    assert ce.calls[1]["kw"]["NextPageToken"] == "t2"
    # second run: cache, no request
    out2 = json.loads(run("spend", "month", "--month", "2026-11").output)
    assert out2["cache"]["hit"] is True and out2["requests_sent"] == 0 and len(ce.calls) == 2
    assert out2["lines"] == out["lines"]


def test_open_month_cached_6h_then_refetched(ce, home, monkeypatch):
    ce.replies += [page([group("EC2", "project$a", "1")], estimated=True)] * 2
    out = json.loads(run("spend", "month").output)
    assert out["month"] == "2026-12" and out["complete"] is False and out["aws_estimated"] is True
    monkeypatch.setattr(cli_mod, "_now", lambda: NOW + timedelta(hours=5, minutes=59))
    assert json.loads(run("spend", "month").output)["cache"]["hit"] is True
    monkeypatch.setattr(cli_mod, "_now", lambda: NOW + timedelta(hours=6))
    assert json.loads(run("spend", "month").output)["cache"]["hit"] is False
    assert len(ce.calls) == 2


def test_closed_but_estimated_month_not_final(ce, home):
    ce.replies += [page([group("EC2", "project$a", "1")], estimated=True)]
    out = json.loads(run("spend", "month", "--month", "2026-11").output)
    assert out["complete"] is False and out["cache"]["final"] is False


def test_refresh_skips_cache(ce, home):
    ce.replies += [page([]), page([])]
    run("spend", "month", "--month", "2026-11")
    assert json.loads(run("spend", "month", "--month", "2026-11", "--refresh").output)["requests_sent"] == 1
    assert len(ce.calls) == 2


def test_cap_refuses_before_any_call(ce, home):
    cap(home, 0)
    r = run("spend", "month", "--month", "2026-11")
    out = json.loads(r.output)
    assert r.exit_code == 1 and out["type"] == "GuardError" and out["retryable"] is False
    assert not ce.calls and not (home / "requests.jsonl").exists()


def test_cap_mid_pagination_gives_no_total_and_no_cache(ce, home):
    cap(home, 1)
    ce.replies += [page([group("EC2", "project$a", "1")], token="t2")]
    r = run("spend", "month", "--month", "2026-11")
    out = json.loads(r.output)
    assert r.exit_code == 1 and "no partial total" in out["error"] and "total" not in out
    assert len(ce.calls) == 1 and not (home / "cache").exists()


def test_cap_counts_today_only(ce, home):
    cap(home, 1)
    log = g.RequestLog(home / "requests.jsonl")
    log.append({"ts": (NOW - timedelta(days=1)).isoformat()})
    ce.replies += [page([])]
    assert run("spend", "month", "--month", "2026-11").exit_code == 0
    assert run("spend", "month", "--month", "2026-10").exit_code == 1  # 1 sent today now


def test_unreadable_log_fails_closed(ce, home):
    (home / "requests.jsonl").write_text("garbage\n")
    r = run("spend", "month", "--month", "2026-11")
    assert r.exit_code == 1 and "unreadable" in json.loads(r.output)["error"] and not ce.calls


def test_unwritable_log_sends_nothing(ce, home, monkeypatch):
    def boom(self, row):
        raise OSError("disk full")
    monkeypatch.setattr(g.RequestLog, "append", boom)
    r = run("spend", "month", "--month", "2026-11")
    assert r.exit_code == 1 and not ce.calls


def test_dry_run_sends_nothing(ce, home):
    out = json.loads(run("spend", "month", "--month", "2026-11", "--dry-run").output)
    assert out["dry_run"] is True and out["allowed"] is True and out["usd_per_request"] == "0.01"
    assert not ce.calls and not (home / "requests.jsonl").exists()


def test_dry_run_shows_cache_hit(ce, home):
    ce.replies += [page([group("EC2", "project$a", "1")])]
    run("spend", "month", "--month", "2026-11")
    out = json.loads(run("spend", "month", "--month", "2026-11", "--dry-run").output)
    assert out["cache"]["hit"] is True and out["total"] == "1" and len(ce.calls) == 1


@pytest.mark.parametrize("exc,retryable", [(client_error("RequestChangedException"), False),
                                           (client_error("InvalidNextTokenException"), False),
                                           (client_error("LimitExceededException"), True),
                                           (EndpointConnectionError(endpoint_url="https://ce"), True)])
def test_error_mid_pagination_no_total_no_cache(ce, home, exc, retryable):
    ce.replies += [page([group("EC2", "project$a", "1")], token="t2"), exc]
    r = run("spend", "month", "--month", "2026-11")
    out = json.loads(r.output)
    assert r.exit_code == 1 and "total" not in out and out["retryable"] is retryable
    assert not (home / "cache").exists()
    assert len(g.RequestLog(home / "requests.jsonl").rows()) == 2  # both requests counted


def test_no_credentials(ce, home):
    ce.replies += [NoCredentialsError()]
    out = json.loads(run("spend", "month", "--month", "2026-11").output)
    assert out["code"] == "no_credentials" and "AWS_PROFILE" in out["error"]


def test_tag_key_changes_cache_key(ce, home):
    ce.replies += [page([group("EC2", "project$a", "1")]), page([group("EC2", "team$x", "1")])]
    run("spend", "month", "--month", "2026-11")
    cap(home, 20, tag="team")
    out = json.loads(run("spend", "month", "--month", "2026-11").output)
    assert out["cache"]["hit"] is False and out["lines"][0]["project"] == "x"


@pytest.mark.parametrize("cfg", [{"max_ce_requests_per_day": -1}, {"max_ce_requests_per_day": "20"},
                                 {"max_ce_requests_per_day": True}, {"tag_key": ""}, {"tag_key": "a\nb"}])
def test_bad_config(ce, home, cfg):
    (home / "config.json").write_text(json.dumps(cfg))
    assert run("spend", "month", "--month", "2026-11").exit_code == 1 and not ce.calls


def test_future_month_refused(ce, home):
    assert run("spend", "month", "--month", "2027-01").exit_code == 1 and not ce.calls


def test_status_sends_no_ce_request(ce, home):
    out = json.loads(run("status").output)
    assert out["account"] == "123456789012" and out["requests_today"] == 0
    assert out["max_ce_requests_per_day"] == 20 and not ce.calls


def test_audit_list(ce, home):
    ce.replies += [page([])]
    run("spend", "month", "--month", "2026-11")
    out = json.loads(run("audit", "list").output)
    assert out["count"] == 1 and out["data"][0]["month"] == "2026-11"


@pytest.mark.parametrize("text", ["null", "[]", "3", '"x"'])
def test_non_object_config_is_value_error(tmp_path, text):
    (tmp_path / "config.json").write_text(text)
    with pytest.raises(ValueError, match="JSON object"):
        g.Config.load(tmp_path / "config.json")
