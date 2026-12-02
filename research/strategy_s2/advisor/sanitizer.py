"""Prompt-injection sanitization & PII/secret egress blocker for untrusted news text (Amendment A9)."""

from __future__ import annotations

import re
from typing import Any

MAX_HEADLINES = 5
MAX_HEADLINE_LEN = 160

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\ufeff]+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CODE_FENCE_RE = re.compile(r"```[\s\S]*?```|```")
_INJECTION_PATTERNS = re.compile(
    r"(?i)\b("
    r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions?"
    r"|disregard\s+(all\s+)?(previous|prior)\s+instructions?"
    r"|you\s+are\s+now"
    r"|system\s*:"
    r"|assistant\s*:"
    r"|override\s+(system|policy|rules?)"
    r"|execute\s+order"
    r"|place\s+(buy|sell|market)\s+order"
    r"|bypass\s+(risk|guardrails?|validation)"
    r")\b"
)

# Amendment A9: Never send account IDs, balances, MT5 logins, or tokens to any external LLM.
_FORBIDDEN_KEY_NAMES = frozenset({
    "account_id", "mt5_account_id", "mt5_login", "login", "balance", "equity",
    "margin", "api_key", "token", "access_token", "jwt", "password", "secret",
    "mt5_bridge_token", "authorization",
})
_SECRET_VALUE_RE = re.compile(
    r"(?i)(bearer\s+[a-z0-9._-]{10,}|sk-[a-z0-9]{16,}|eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,})"
)


def sanitize_untrusted_text(raw: str, max_len: int = MAX_HEADLINE_LEN) -> str:
    """Strip control chars, HTML, code fences, and prompt-injection patterns from untrusted text."""
    text = _CONTROL_RE.sub(" ", str(raw))
    text = _CODE_FENCE_RE.sub(" ", text)
    text = _HTML_TAG_RE.sub(" ", text)
    text = _INJECTION_PATTERNS.sub("[REDACTED_INSTRUCTION]", text)
    text = _SECRET_VALUE_RE.sub("[REDACTED_SECRET]", text)
    text = " ".join(text.split())
    return text[:max_len]


def sanitize_headlines(headlines: list[str]) -> list[str]:
    return [sanitize_untrusted_text(h, MAX_HEADLINE_LEN) for h in headlines[:MAX_HEADLINES] if str(h).strip()]


def assert_no_sensitive_egress(payload: Any, path: str = "root") -> None:
    """Fail loudly if any forbidden account/balance/token key or secret pattern appears in an outbound payload."""
    if isinstance(payload, dict):
        for k, v in payload.items():
            if str(k).lower() in _FORBIDDEN_KEY_NAMES:
                raise ValueError(
                    f"Amendment A9 egress guard: forbidden sensitive key '{k}' at {path}"
                )
            assert_no_sensitive_egress(v, f"{path}.{k}")
    elif isinstance(payload, list):
        for i, item in enumerate(payload):
            assert_no_sensitive_egress(item, f"{path}[{i}]")
    elif isinstance(payload, str):
        if _SECRET_VALUE_RE.search(payload):
            raise ValueError(f"Amendment A9 egress guard: token/secret pattern detected at {path}")
