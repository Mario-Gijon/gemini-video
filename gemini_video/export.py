"""Save a response and allowlisted comparison metadata to a chosen directory."""
import json
import math
import os
from pathlib import Path
import re
import tempfile

from .credentials import Credential
from .metrics import extract_usage, estimate_cost, estimate_text_cost
from .options import effective_options
from .worker import FINISH_REASONS, Result


class ExportError(Exception):
    """Safe export failure."""


def metadata(result: Result) -> dict:
    usage = extract_usage(result.usage)
    times = {"generation": result.generation_seconds, "total": result.total_seconds,
             "upload": result.upload_seconds, "processing": result.processing_seconds}
    required_times = list(times.values()) if result.input_type == "video" else [times['generation'], times['total']]
    if (any(type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in required_times)
            or result.input_type == 'text' and (times['upload'] is not None or times['processing'] is not None)):
        raise ExportError("Invalid timing metadata.")
    options = effective_options(result.options, result.input_type)
    estimate = (estimate_text_cost() if result.input_type == 'text'
                else estimate_cost(usage, result.options.model, result.options.mode))
    reason = result.finish_reason if result.finish_reason in FINISH_REASONS else "UNKNOWN"
    return {
        "schema_version": 1,
        "project": result.project_label,
        "input_type": result.input_type,
        "options": options,
        "finish_reason": reason,
        "partial": reason == "MAX_TOKENS",
        "usage": usage,
        "cost_estimate": estimate.as_dict(),
        "seconds": times,
        "cleanup_failed": bool(result.cleanup_failed),
    }


def save_result(directory: Path, stem: str, result: Result, credential: Credential | None = None, *, overwrite=False, extension="txt"):
    if (not isinstance(stem, str) or not stem or stem in {".", ".."} or len(stem.encode("utf-8")) > 240
            or any(c in stem for c in ("/", "\\", "\0")) or extension not in {"txt", "md"}):
        raise ExportError("Invalid export name.")
    directory = Path(directory)
    destinations = [directory / (stem + "." + extension), directory / (stem + ".json")]
    try:
        payloads = [result.text.encode("utf-8"),
                    (json.dumps(metadata(result), indent=2, ensure_ascii=False) + "\n").encode("utf-8")]
    except (ValueError, TypeError, UnicodeError):
        raise ExportError("Invalid export data.") from None
    if credential and any(credential.redact(data.decode("utf-8")) != data.decode("utf-8") for data in payloads):
        raise ExportError("Export contains a credential.")
    temporary = []
    created = []
    try:
        if not directory.is_dir():
            raise ExportError("Export directory is unavailable.")
        if not overwrite and any(os.path.lexists(p) for p in destinations):
            raise ExportError("Export already exists.")
        if overwrite and any(p.is_symlink() or (p.exists() and not p.is_file()) for p in destinations):
            raise ExportError("Unsafe export destination.")
        for data in payloads:
            fd, name = tempfile.mkstemp(prefix=".gemini-export-", dir=directory)
            temporary.append(Path(name))
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        for temp, dest in zip(temporary, destinations):
            if overwrite:
                os.replace(temp, dest)
            else:
                # A hard link publishes without replacing a concurrently created file.
                os.link(temp, dest)
                created.append(dest)
        return tuple(destinations)
    except OSError:
        if not overwrite:
            for dest in created:
                try:
                    dest.unlink()
                except OSError:
                    pass
        raise ExportError("Export could not be saved.") from None
    finally:
        for temp in temporary:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass


def save_report(directory: Path, stem: str, report: dict, credential: Credential | None = None):
    """Publish a validated standalone H1 JSON report without replacing any file."""
    from .report import ReportError, validate_report
    if (not isinstance(stem, str) or not stem or stem in {'.', '..'}
            or len(stem.encode('utf-8')) > 240 or any(c in stem for c in ('/', '\\', '\0'))):
        raise ExportError('Invalid export name.')
    try:
        validated = validate_report(report)
        plain = json.dumps(validated, ensure_ascii=False, allow_nan=False)
        data = (json.dumps(validated, ensure_ascii=True, indent=2, allow_nan=False) + '\n').encode('utf-8')
    except (ReportError, TypeError, ValueError, UnicodeError):
        raise ExportError('Invalid export data.') from None
    if credential and credential.redact(plain) != plain:
        raise ExportError('Export contains a credential.')
    directory = Path(directory)
    temp = None
    try:
        if not directory.is_dir(): raise ExportError('Export directory is unavailable.')
        fd, name = tempfile.mkstemp(prefix='.gemini-report-', dir=directory)
        temp = Path(name)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        dest = directory / (stem + '.report.json')
        os.link(temp, dest)
        return dest
    except OSError:
        raise ExportError('Report could not be saved.') from None
    finally:
        if temp is not None:
            try: temp.unlink()
            except FileNotFoundError: pass
