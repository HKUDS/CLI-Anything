"""Minimal Porkbun API v3 client.

Every call is POST with a JSON body. Auth keys go in the body.
Errors: {"status": "ERROR", "code", "message", "next_action": {"hint", "retryable"}}.
Some errors (rate limits on checkDomain) arrive with HTTP 200, so the
`status` field decides, not the HTTP code.
Spec: https://porkbun.com/api/json/v3/spec
"""

from __future__ import annotations

import os

API_BASE = "https://api.porkbun.com/api/json/v3"
ENV_KEY = "PORKBUN_API_KEY"
ENV_SECRET = "PORKBUN_SECRET_API_KEY"


class PorkbunError(RuntimeError):
    def __init__(self, message: str, code: str | None = None, hint: str | None = None,
                 retryable: bool = False, http_status: int | None = None):
        full = f"{message} ({hint})" if hint else message
        if code:
            full = f"{code}: {full}"
        super().__init__(full)
        self.code = code
        self.hint = hint
        self.retryable = retryable
        self.http_status = http_status


def get_keys() -> tuple[str, str]:
    api = os.environ.get(ENV_KEY, "").strip()
    secret = os.environ.get(ENV_SECRET, "").strip()
    if not api or not secret:
        raise RuntimeError(
            f"{ENV_KEY} and {ENV_SECRET} must both be set. Create keys at "
            "https://porkbun.com/account/api (sandbox keys start with pk1_sb_)."
        )
    return api, secret


class PorkbunClient:
    def __init__(self, api_key: str | None, secret: str | None,
                 base_url: str = API_BASE, session=None):
        if session is None:
            import requests

            session = requests.Session()
        self.api_key = api_key
        self.secret = secret
        self.base_url = base_url.rstrip("/")
        self.session = session

    def call(self, path: str, body: dict | None = None, auth: bool = True,
             idempotency_key: str | None = None) -> dict:
        payload = dict(body or {})
        if auth:
            if not self.api_key or not self.secret:
                raise RuntimeError(f"{ENV_KEY} and {ENV_SECRET} must both be set.")
            payload["apikey"] = self.api_key
            payload["secretapikey"] = self.secret
        headers = {"Content-Type": "application/json"}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        try:
            resp = self.session.post(self.base_url + path, json=payload,
                                     headers=headers, timeout=60)
        except OSError as e:  # requests.RequestException subclasses IOError
            raise PorkbunError(f"Could not reach Porkbun: {e}", code="NETWORK",
                               retryable=True) from e
        try:
            data = resp.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise PorkbunError(f"Porkbun returned HTTP {resp.status_code} with no JSON body",
                               http_status=resp.status_code,
                               retryable=resp.status_code >= 500)
        if resp.status_code >= 400 or data.get("status") == "ERROR":
            nxt = data.get("next_action") or {}
            raise PorkbunError(
                data.get("message") or f"Porkbun returned HTTP {resp.status_code}",
                code=data.get("code"),
                hint=nxt.get("hint"),
                retryable=bool(nxt.get("retryable")),
                http_status=resp.status_code,
            )
        return data
