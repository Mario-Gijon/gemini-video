"""Synchronous worker core. Supply an SDK-compatible client explicitly."""
from dataclasses import dataclass
import time
import re
from pathlib import Path

from .credentials import Credential
from .metrics import field, enum_name, extract_usage, estimate_cost, estimate_text_cost, Estimate
from .options import Options, effective_options, generation_arguments, text_generation_arguments
from .local_media import UploadSource


class WorkerError(Exception):
    def __init__(self, code: str, cleanup_failed=False):
        allowed = {"client_configuration", "access_rejected", "invalid_options", "invalid_input", "upload_failed",
                   "invalid_upload", "processing_failed", "file_processing_failed",
                   "processing_timeout", "invalid_active_file", "generation_failed"}
        self.code = code if code in allowed else "worker_failed"
        self.cleanup_failed = cleanup_failed
        super().__init__(self.code)


@dataclass(frozen=True)
class Result:
    text: str
    finish_reason: str
    partial: bool
    options: Options
    usage: dict
    estimate: Estimate
    generation_seconds: float
    total_seconds: float
    upload_seconds: float | None
    processing_seconds: float | None
    cleanup_failed: bool
    project_label: str | None = None
    input_type: str = "video"


def make_sdk_client(credential: Credential):
    """Explicit opt-in factory. Import and client construction occur only when called."""
    try:
        from google import genai
        return genai.Client(
            vertexai=False, api_key=credential.sdk_value(),
            http_options={"timeout": 60_000, "retry_options": {"attempts": 1}},
        )
    except Exception:
        raise WorkerError("client_configuration") from None


FINISH_REASONS = {
    "STOP", "MAX_TOKENS", "SAFETY", "RECITATION", "LANGUAGE", "OTHER",
    "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "MALFORMED_FUNCTION_CALL",
    "UNEXPECTED_TOOL_CALL", "IMAGE_SAFETY", "NO_IMAGE", "FINISH_REASON_UNSPECIFIED",
}


class VideoWorker:
    def __init__(self, client, credential: Credential, *, clock=time.monotonic, sleep=time.sleep,
                 processing_timeout=180.0, poll_interval=2.0):
        if not 0 < processing_timeout <= 3600 or not 0 < poll_interval <= 60:
            raise ValueError("Invalid polling limits")
        self.client = client
        self.credential = credential
        self.clock = clock
        self.sleep = sleep
        self.processing_timeout = processing_timeout
        self.poll_interval = poll_interval

    @staticmethod
    def _http(seconds=60):
        return {"http_options": {"timeout": max(1, int(seconds * 1000)), "retry_options": {"attempts": 1}}}

    def run(self, path: Path | None, prompt: str, options: Options = Options(), progress=None) -> Result:
        input_type = "text" if path is None else "video"
        try:
            effective_options(options, input_type)
        except (ValueError, TypeError):
            raise WorkerError("invalid_options") from None
        if not isinstance(prompt, str) or not prompt.strip():
            raise WorkerError("invalid_input")
        if path is not None:
            try:
                if not Path(path).is_file():
                    raise WorkerError("invalid_input")
            except (TypeError, ValueError, OSError):
                raise WorkerError("invalid_input") from None
        start = self.clock()
        name = None
        failure = None
        cleanup_failed = False
        stage = "generation_failed" if path is None else "upload_failed"
        upload_seconds = processing_seconds = None
        uri = None

        def report(event):
            if progress is not None:
                progress(event)

        try:
            if path is not None:
                report("uploading")
                upload_config = self._http()
                if isinstance(path, UploadSource):
                    upload_config["mime_type"] = path.mime_type
                uploaded = self.client.files.upload(file=str(path), config=upload_config)
                name = field(uploaded, "name")
                if not isinstance(name, str) or not re.fullmatch(r"files/[A-Za-z0-9_-]+", name):
                    name = None
                    raise WorkerError("invalid_upload")
                upload_end = self.clock()
                stage = "processing_failed"
                deadline = upload_end + self.processing_timeout
                current = uploaded
                report("processing")
                while True:
                    state = enum_name(field(current, "state"))
                    if state == "ACTIVE":
                        break
                    if state != "PROCESSING":
                        raise WorkerError("file_processing_failed")
                    remaining = deadline - self.clock()
                    if remaining <= 0:
                        raise WorkerError("processing_timeout")
                    self.sleep(min(self.poll_interval, remaining))
                    remaining = deadline - self.clock()
                    if remaining <= 0:
                        raise WorkerError("processing_timeout")
                    current = self.client.files.get(name=name, config=self._http(min(60, remaining)))
                    if self.clock() >= deadline:
                        raise WorkerError("processing_timeout")
                processing_end = self.clock()
                upload_seconds = upload_end - start
                processing_seconds = processing_end - upload_end
                uri = field(current, "uri")
                mime = field(current, "mime_type")
                if not isinstance(uri, str) or not uri or not isinstance(mime, str) or not mime.startswith("video/"):
                    raise WorkerError("invalid_active_file")
            stage = "generation_failed"
            report("generating")
            args = (text_generation_arguments(options, prompt) if path is None
                    else generation_arguments(options, uri, mime, prompt))
            generation_start = self.clock()
            response = self.client.models.generate_content(
                **{**args, "config": {**args["config"], **self._http(600)}}
            )
            generation_end = self.clock()
            candidates = field(response, "candidates") or []
            candidate = candidates[0] if candidates else None
            reason = enum_name(field(candidate, "finish_reason"))
            reason = reason if reason in FINISH_REASONS else "UNKNOWN"
            content = field(candidate, "content")
            parts = field(content, "parts") or []
            chunks = [field(p, "text") for p in parts if not field(p, "thought") and isinstance(field(p, "text"), str)]
            text = self.credential.redact("".join(chunks))
            # The uploaded URI and free prompt never enter metadata or diagnostics.
            if uri:
                text = text.replace(uri, "[REDACTED]")
            usage = extract_usage(field(response, "usage_metadata"))
            estimate = (estimate_text_cost() if path is None
                        else estimate_cost(usage, options.model, options.mode))
        except WorkerError as exc:
            failure = exc.code
        except Exception as exc:
            code = field(exc, "code")
            details = field(field(exc, "details"), "error")
            reasons = field(details, "details")
            invalid_key = isinstance(reasons, list) and any(
                field(reason, "reason") in ("API_KEY_INVALID", "API_KEY_EXPIRED")
                for reason in reasons
            )
            failure = "access_rejected" if code in (401, 403) or invalid_key else stage
        finally:
            if name is not None:
                try:
                    self.client.files.delete(name=name, config=self._http())
                except Exception:
                    cleanup_failed = True
        if failure is not None:
            raise WorkerError(failure, cleanup_failed) from None
        return Result(text, reason, reason == "MAX_TOKENS", options, usage, estimate,
                      generation_end - generation_start, self.clock() - start,
                      upload_seconds, processing_seconds, cleanup_failed, input_type=input_type)
