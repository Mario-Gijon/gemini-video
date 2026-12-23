"""Single-flight dispatch and explicit live boundary for the GTK interface."""
from threading import Thread
import time

from .credentials import CredentialError, CredentialStore
from .metrics import estimate_cost, estimate_text_cost, extract_usage
from .worker import Result, VideoWorker, WorkerError, make_sdk_client


def live_run(path, prompt, options, progress, *, credential=None):
    """Called only by an explicit Analyze action in live mode."""
    if credential is None:
        raise WorkerError("client_configuration")
    client = make_sdk_client(credential)
    try:
        return VideoWorker(client, credential).run(path, prompt, options, progress)
    finally:
        try:
            client.close()
        except Exception:
            pass


def demo_run(path, prompt, options, progress):
    """Fixed simulation. Does not access credentials, SDK or network."""
    for stage in (("generating",) if path is None else ("uploading", "processing", "generating")):
        progress(stage)
        time.sleep(0.12)
    usage = extract_usage({"prompt_token_count": 120, "cached_content_token_count": 0,
                           "tool_use_prompt_token_count": 0, "candidates_token_count": 45,
                           "thoughts_token_count": 15, "total_token_count": 180})
    if path is None:
        return Result("## Resultado simulado\n\nRespuesta de ejemplo a una instrucción de texto.\n",
                      "STOP", False, options, usage, estimate_text_cost(),
                      0.12, 0.12, None, None, False, input_type="text")
    return Result("## Resultado simulado\n\nEl vídeo contiene una escena de ejemplo.\n",
                  "STOP", False, options, usage, estimate_cost(usage, options.model, options.mode),
                  0.12, 0.36, 0.12, 0.12, False)


class ErrorInfo(tuple):
    """Two-item compatibility with sanitized stage metadata."""
    def __new__(cls, code, cleanup, stage=None):
        value = super().__new__(cls, (code, cleanup))
        value.stage = stage
        return value


class Session:
    """All state transitions occur on the caller's main thread."""
    def __init__(self, dispatch, schedule, on_progress, on_done):
        self.dispatch = dispatch
        self.schedule = schedule
        self.on_progress = on_progress
        self.on_done = on_done
        self.busy = False

    def start(self, path, prompt, options, *, dispatch=None, project_label=None):
        if self.busy:
            return False
        self.busy = True

        def progress(stage):
            if stage in {"uploading", "processing", "generating"}:
                self.schedule(self.on_progress, stage)

        def run():
            try:
                result = (dispatch or self.dispatch)(path, prompt, options, progress)
                if project_label is not None:
                    from dataclasses import replace
                    result = replace(result, project_label=project_label)
            except WorkerError as exc:
                self.schedule(self._finish, None, ErrorInfo(exc.code, exc.cleanup_failed, exc.stage))
            except Exception:
                self.schedule(self._finish, None, ("worker_failed", False))
            else:
                self.schedule(self._finish, result, None)

        try:
            Thread(target=run, name="video-analysis", daemon=False).start()
        except RuntimeError:
            self.busy = False
            return False
        return True

    def start_report(self, path, kind, context, options, *, dispatch=None, project_label=None, instruction='', tracking=False):
        """One explicit report request using the same single-flight worker and options."""
        if kind == 'clip':
            from .clip_contract import clip_prompt
            prompt = clip_prompt(context, instruction, tracking=tracking)
        else:
            from .report import report_prompt
            prompt = report_prompt(kind, context, instruction)
        return self.start(path, prompt, options, dispatch=dispatch, project_label=project_label)

    def _finish(self, result, error):
        self.busy = False
        self.on_done(result, error)
