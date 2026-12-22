"""Allowlisted diagnostics. Never retain provider messages or arbitrary details."""
import json

STAGES = frozenset({"upload", "processing", "generation", "response"})
CODES = frozenset({"invalid_key", "authentication", "permission", "bad_request",
                   "not_found", "quota", "rate_limit", "resource_exhausted",
                   "unavailable", "overload", "service", "timeout", "transport",
                   "response"})

REASONS = {
    "API_KEY_INVALID": "invalid_key", "API_KEY_EXPIRED": "invalid_key",
    "RATE_LIMIT_EXCEEDED": "rate_limit", "QUOTA_EXCEEDED": "quota",
    "DAILY_LIMIT_EXCEEDED": "quota", "RESOURCE_QUOTA_EXCEEDED": "quota",
    "OVERLOADED": "overload", "SERVICE_OVERLOADED": "overload",
    "MODEL_OVERLOADED": "overload",
}


def _structured_reason(details):
    # Google ErrorInfo may appear directly in details or under error.details.
    if isinstance(details, dict):
        details = details.get("error", details)
        if isinstance(details, dict):
            details = details.get("details", [])
    if isinstance(details, list):
        for item in details[:100]:
            if isinstance(item, dict):
                reason = item.get("reason")
                if isinstance(reason, str) and reason in REASONS:
                    return REASONS[reason]
    return None


def classify(exc):
    """Return a fixed code or None when the exception is unrecognized."""
    from google.genai import errors
    import httpx2
    from pydantic import ValidationError

    # Some SDK adapters expose the same structured fields on non-API errors.
    code = getattr(exc, "code", None)
    if type(code) is int:
        reason = _structured_reason(getattr(exc, "details", None))
        if code in (400, 401, 403) and reason == "invalid_key":
            return reason
        if code == 429:
            return reason if reason in ("quota", "rate_limit") else "resource_exhausted"
        if code == 503:
            return "overload" if reason == "overload" else "unavailable"
        return {400: "bad_request", 401: "authentication", 403: "permission",
                404: "not_found", 408: "timeout", 504: "timeout"}.get(
                    code, "service" if 500 <= code <= 599 else None)
    if isinstance(exc, errors.APIError):
        status = getattr(exc, "status", None)
        reason = _structured_reason(getattr(exc, "details", None))
        if status == "UNAVAILABLE":
            return "overload" if reason == "overload" else "unavailable"
        if status == "DEADLINE_EXCEEDED":
            return "timeout"
        if status == "RESOURCE_EXHAUSTED":
            return reason if reason in ("quota", "rate_limit") else "resource_exhausted"
        return None
    if isinstance(exc, (httpx2.TimeoutException, TimeoutError)):
        return "timeout"
    if isinstance(exc, (httpx2.TransportError, OSError)):
        return "transport"
    if isinstance(exc, (ValidationError, json.JSONDecodeError, UnicodeError)):
        return "response"
    return None
