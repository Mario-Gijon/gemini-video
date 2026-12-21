"""Allowlisted usage and conservative Standard tariff estimates."""
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from collections.abc import Mapping

TARIFF = {
    "model": "gemini-helium",
    "tier": "standard",
    "snapshot_date": "2026-12-21",
    "source": "https://aistudio.google.com/docs/pricing#gemini-helium",
    "usage_contract": "https://aistudio.google.com/api-reference/generate-content",
    "currency": "USD",
    "per_million": {"input": "1.50", "output_including_thinking": "7.50", "cache_read": "0.075"},
}

FIELDS = (
    "total_token_count", "prompt_token_count", "tool_use_prompt_token_count",
    "cached_content_token_count", "thoughts_token_count", "candidates_token_count",
)
DETAILS = (
    "prompt_tokens_details", "cache_tokens_details", "candidates_tokens_details",
    "tool_use_prompt_tokens_details",
)
MODALITIES = {"MODALITY_UNSPECIFIED", "TEXT", "IMAGE", "VIDEO", "AUDIO", "DOCUMENT", "OTHER"}


def field(obj, name):
    return obj.get(name) if isinstance(obj, Mapping) else getattr(obj, name, None)


def enum_name(value):
    return value.name if isinstance(value, Enum) else value if isinstance(value, str) else None


def count(value):
    return value if type(value) is int and value >= 0 else None


def extract_usage(metadata) -> dict:
    result = {name: count(field(metadata, name)) for name in FIELDS}
    for name in DETAILS:
        details = field(metadata, name)
        if not isinstance(details, (tuple, list)):
            result[name] = None
            continue
        result[name] = []
        for item in details:
            modality = enum_name(field(item, "modality"))
            result[name].append({
                "modality": modality if modality in MODALITIES else "OTHER",
                "token_count": count(field(item, "token_count")),
            })
    tier = enum_name(field(metadata, "service_tier"))
    result["service_tier"] = tier.lower() if tier and tier.lower() in {"standard", "flex", "priority", "unspecified"} else None
    return result


@dataclass(frozen=True)
class Estimate:
    status: str
    components: dict[str, Decimal]
    reasons: tuple[str, ...]
    has_tariff: bool = True

    def as_dict(self):
        return {
            "status": self.status,
            "components_usd": {k: str(v) for k, v in self.components.items()},
            "estimated_usd": str(sum(self.components.values(), Decimal(0))) if self.components else None,
            "reasons": list(self.reasons),
            "tariff": TARIFF if self.has_tariff else None,
        }


def estimate_text_cost() -> Estimate:
    # The existing tariff does not establish a text-only consumption contract.
    return Estimate("unavailable", {}, ("No verified text-only tariff and usage contract is available.",), False)


def estimate_cost(usage: dict, model: str, mode: str, tier: str = "standard") -> Estimate:
    if model != TARIFF["model"] or tier != "standard" or usage.get("service_tier") not in (None, "standard"):
        return Estimate("unavailable", {}, ("No matching tariff for the effective model and tier.",), False)
    components = {}
    reasons = []
    rate = {k: Decimal(v) / Decimal(1_000_000) for k, v in TARIFF["per_million"].items()}
    output = usage.get("candidates_token_count")
    thoughts = usage.get("thoughts_token_count")
    if output is not None and thoughts is not None:
        components["output_including_thinking"] = (output + thoughts) * rate["output_including_thinking"]
    else:
        reasons.append("Output and thinking counts are both required for the combined output estimate.")
    prompt = usage.get("prompt_token_count")
    cached = usage.get("cached_content_token_count")
    tools = usage.get("tool_use_prompt_token_count")
    # Agentic accounting may report cached tokens beyond the initial prompt.
    # Do not infer a disjoint input partition for that workflow.
    if mode in {"AGENTIC", "AUTO"}:
        reasons.append("Agentic or automatic input, tool and cache partitions cannot be reconciled safely.")
    elif mode != "STATIC":
        reasons.append("Unknown processing mode.")
    elif prompt is None or cached is None or tools != 0:
        reasons.append("A complete input/cache partition with zero tool tokens is unavailable.")
    elif cached > prompt:
        reasons.append("Cached tokens exceed the reported prompt partition.")
    else:
        components["uncached_input"] = (prompt - cached) * rate["input"]
        components["cache_read"] = cached * rate["cache_read"]
    total = usage.get("total_token_count")
    if total is not None and output is not None and thoughts is not None:
        if total < output + thoughts:
            return Estimate("unavailable", {}, ("Reported total is smaller than output and thinking.",))
        if mode == "STATIC" and prompt is not None and tools == 0 and total != prompt + output + thoughts:
            components.pop("uncached_input", None)
            components.pop("cache_read", None)
            reasons.append("Reported total does not match the known token partition.")
    status = "complete" if not reasons else "partial" if components else "unavailable"
    return Estimate(status, components, tuple(reasons))
