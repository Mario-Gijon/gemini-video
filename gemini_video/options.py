"""Validated request options. Capabilities are keyed by exact model ID."""
from dataclasses import dataclass
import math
import re

MODEL = "gemini-helium"
FLASH = "gemini-3.8-flash"
MODEL_ID = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}\Z")


def capabilities(model=MODEL) -> dict:
    """Return UI-safe choices. Discovery alone never enables video or controls."""
    helium = model == MODEL
    return {
        "model": model,
        "text": True,
        "video": helium or model == FLASH,
        "modes": {"AGENTIC": {"fps": False}, "STATIC": {"fps": True}, "AUTO": {"fps": True}} if helium else {},
        "thinking_levels": ["MINIMAL", "LOW", "MEDIUM", "HIGH"] if helium else [],
        "resolutions": ["LOW", "MEDIUM", "HIGH"] if helium else [],
        "fps_range": (0, 24) if helium else None,
        "max_output_tokens": 65536 if helium else None,
        "service_tier": "standard" if helium else None,
    }


@dataclass(frozen=True)
class Options:
    model: str = MODEL
    mode: str | None = "AGENTIC"
    thinking: str | None = "HIGH"
    resolution: str | None = "HIGH"
    fps: float | None = None
    max_output_tokens: int | None = None
    discovered: bool = False


def default_options(model, *, discovered=False):
    if model == MODEL:
        return Options()
    return Options(model=model, mode=None, thinking=None, resolution=None, discovered=discovered)


def effective_options(options: Options, input_type: str = "video") -> dict:
    if input_type not in {"video", "text"}:
        raise ValueError("Unsupported input type")
    if (not isinstance(options.model, str) or not MODEL_ID.fullmatch(options.model)
            or options.model != MODEL and options.discovered is not True):
        raise ValueError("Unsupported model")
    caps = capabilities(options.model)
    if input_type == "video" and not caps["video"]:
        raise ValueError("Video is unavailable for this model")
    if options.thinking is not None and options.thinking not in caps["thinking_levels"]:
        raise ValueError("Unsupported thinking level")
    if caps["thinking_levels"] and options.thinking is None:
        raise ValueError("A thinking level is required")
    if options.max_output_tokens is not None and (
        type(options.max_output_tokens) is not int or not caps["max_output_tokens"]
        or not 0 < options.max_output_tokens <= caps["max_output_tokens"]
    ):
        raise ValueError("Unsupported maximum output tokens")
    if not caps["modes"] and any(v is not None for v in (options.mode, options.resolution, options.fps)):
        raise ValueError("Unsupported media controls")
    result = {"model": options.model}
    if options.thinking is not None:
        result["thinking_level"] = options.thinking
    if caps["service_tier"]:
        result["service_tier"] = caps["service_tier"]
    if options.max_output_tokens is not None:
        result["max_output_tokens"] = options.max_output_tokens
    if input_type == "text":
        return result
    if caps["modes"]:
        if options.mode not in caps["modes"] or options.resolution not in caps["resolutions"]:
            raise ValueError("Unsupported media options")
        if options.fps is not None:
            if not caps["modes"][options.mode]["fps"]:
                raise ValueError("FPS is unavailable in this mode")
            if type(options.fps) not in (int, float) or not math.isfinite(options.fps) or not 0 < options.fps <= 24:
                raise ValueError("FPS must be greater than zero and at most 24")
        result["media_processing"] = options.mode
        result["media_resolution"] = "MEDIA_RESOLUTION_" + options.resolution
        if options.fps is not None:
            result["video_metadata"] = {"fps": options.fps}
    return result


def _config(effective):
    config = {}
    if "thinking_level" in effective:
        config["thinking_config"] = {"thinking_level": effective["thinking_level"]}
    for key in ("service_tier", "max_output_tokens", "media_resolution"):
        if key in effective:
            config[key] = effective[key]
    return config


def text_generation_arguments(options: Options, prompt: str) -> dict:
    effective = effective_options(options, "text")
    return {"model": effective["model"], "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "config": _config(effective)}


def generation_arguments(options: Options, uri: str, mime_type: str, prompt: str) -> dict:
    effective = effective_options(options)
    video = {"file_data": {"file_uri": uri, "mime_type": mime_type}}
    for key in ("media_processing", "video_metadata"):
        if key in effective:
            video[key] = effective[key]
    return {"model": effective["model"], "contents": [{"role": "user", "parts": [video, {"text": prompt}]}],
            "config": _config(effective)}
