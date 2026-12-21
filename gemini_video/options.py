"""Validated, non-secret request options for the supported model."""
from dataclasses import dataclass
import math

MODEL = "gemini-helium"


def capabilities() -> dict:
    """Return fresh UI-safe choices for the supported model."""
    return {
        "model": MODEL,
        "modes": {"AGENTIC": {"fps": False}, "STATIC": {"fps": True}, "AUTO": {"fps": True}},
        "thinking_levels": ["MINIMAL", "LOW", "MEDIUM", "HIGH"],
        "resolutions": ["LOW", "MEDIUM", "HIGH"],
        "fps_range": (0, 24),  # lower bound exclusive
        "service_tier": "standard",
    }


@dataclass(frozen=True)
class Options:
    model: str = MODEL
    mode: str = "AGENTIC"
    thinking: str = "HIGH"
    resolution: str = "HIGH"
    fps: float | None = None
    max_output_tokens: int | None = None


def effective_options(options: Options, input_type: str = "video") -> dict:
    if input_type not in {"video", "text"}:
        raise ValueError("Unsupported input type")
    if options.model != MODEL:
        raise ValueError("Unsupported model")
    if options.thinking not in capabilities()["thinking_levels"]:
        raise ValueError("Unsupported thinking level")
    if options.max_output_tokens is not None and (
        type(options.max_output_tokens) is not int or options.max_output_tokens <= 0
    ):
        raise ValueError("Maximum output tokens must be a positive integer")
    result = {"model": options.model, "thinking_level": options.thinking, "service_tier": "standard"}
    if options.max_output_tokens is not None:
        result["max_output_tokens"] = options.max_output_tokens
    if input_type == "text":
        return result
    if options.mode not in capabilities()["modes"]:
        raise ValueError("Unsupported processing mode")
    if options.resolution not in capabilities()["resolutions"]:
        raise ValueError("Unsupported media resolution")
    if options.fps is not None:
        if not capabilities()["modes"][options.mode]["fps"]:
            raise ValueError("FPS is unavailable in AGENTIC mode")
        if type(options.fps) not in (int, float) or not math.isfinite(options.fps) or not 0 < options.fps <= 24:
            raise ValueError("FPS must be greater than zero and at most 24")
    result = {"model": options.model, "media_processing": options.mode, "thinking_level": options.thinking,
              "media_resolution": "MEDIA_RESOLUTION_" + options.resolution, "service_tier": "standard"}
    if options.fps is not None:
        result["video_metadata"] = {"fps": options.fps}
    if options.max_output_tokens is not None:
        result["max_output_tokens"] = options.max_output_tokens
    return result


def text_generation_arguments(options: Options, prompt: str) -> dict:
    effective = effective_options(options, "text")
    config = {"thinking_config": {"thinking_level": effective["thinking_level"]},
              "service_tier": effective["service_tier"]}
    if "max_output_tokens" in effective:
        config["max_output_tokens"] = effective["max_output_tokens"]
    return {"model": effective["model"], "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "config": config}


def generation_arguments(options: Options, uri: str, mime_type: str, prompt: str) -> dict:
    effective = effective_options(options)
    video = {
        "file_data": {"file_uri": uri, "mime_type": mime_type},
        "media_processing": effective["media_processing"],
    }
    if "video_metadata" in effective:
        video["video_metadata"] = effective["video_metadata"]
    config = {
        "media_resolution": effective["media_resolution"],
        "thinking_config": {"thinking_level": effective["thinking_level"]},
        "service_tier": effective["service_tier"],
    }
    if "max_output_tokens" in effective:
        config["max_output_tokens"] = effective["max_output_tokens"]
    return {
        "model": effective["model"],
        "contents": [{"role": "user", "parts": [video, {"text": prompt}]}],
        "config": config,
    }
