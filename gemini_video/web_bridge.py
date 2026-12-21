"""Narrow webview boundary. Paths enter only through native dialogs or native drops."""
from pathlib import Path
from threading import RLock
import os

from .credentials import Credential, CredentialError, CredentialStore
from .export import ExportError, save_result
from .options import Options, capabilities, effective_options
from .session import Session, demo_run, live_run
from .ui_text import ERRORS, format_metrics

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mpeg", ".mpg", ".wmv", ".flv", ".3gp"}


def video_path(value):
    """Validate a local regular video file. Never accept a path from JS."""
    if not isinstance(value, str) or not value or not Path(value).is_absolute():
        return None
    try:
        path = Path(value).resolve(strict=True)
        return path if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES else None
    except (OSError, ValueError, RuntimeError):
        return None


def parse_options(data):
    if not isinstance(data, dict) or set(data) != {"model", "mode", "thinking", "resolution", "fps"}:
        raise ValueError("Invalid options")
    options = Options(**data)
    effective_options(options)
    return options


class Bridge:
    def __init__(self, *, demo=False, store=None, dispatch=None):
        self._lock = RLock()
        self._demo = demo
        self._store = store if store is not None else (None if demo else CredentialStore())
        self._window = None
        self._path = None
        self._result = None
        self._dialog = False
        self._configured = False
        self._status = "Listo"
        self._phase = "idle"
        self._revision = 0
        self._refresh_access()
        self._session = Session(dispatch or (demo_run if demo else live_run), self._schedule,
                                self._progress, self._done)

    def _attach(self, window):
        self._window = window

    def _refresh_access(self):
        try:
            self._configured = bool(self._store and self._store.is_configured())
            self._access = ("Simulación sin conexión" if self._demo else
                            "Clave configurada · Sin validación en línea" if self._configured else
                            "Configura la clave en Ajustes de acceso.")
        except CredentialError:
            self._configured = False
            self._access = "La configuración de acceso no es segura o no está disponible."

    def _changed(self):
        self._revision += 1

    def _schedule(self, callback, *args):
        with self._lock:
            callback(*args)

    def _progress(self, stage):
        self._phase = stage
        self._status = {"uploading": "Subiendo…", "processing": "Esperando el procesamiento…",
                        "generating": "Generando…"}[stage]
        self._changed()

    def _done(self, result, error):
        self._phase = "idle"
        if error:
            code, cleanup = error
            self._status = ERRORS.get(code, "No se pudo completar el análisis.")
            if cleanup:
                self._status += " No se pudo eliminar el archivo remoto."
            if code == "client_configuration" and not self._demo:
                self._configured = False
                self._access = "No se pudo cargar la clave. Vuelve a configurarla."
        else:
            self._result = result
            self._status = "Análisis finalizado."
        self._changed()

    def _select(self, value):
        path = video_path(value)
        with self._lock:
            if self._session.busy:
                return False
            if path is None:
                self._status = "Selecciona un vídeo local compatible."
            else:
                self._path = path
                self._status = "Vídeo seleccionado."
            self._changed()
            return path is not None

    def _drop(self, event):
        files = event.get("dataTransfer", {}).get("files", []) if isinstance(event, dict) else []
        if len(files) != 1 or not isinstance(files[0], dict):
            with self._lock:
                self._status = "Suelta un único vídeo local."
                self._changed()
            return
        self._select(files[0].get("pywebviewFullPath"))

    def _begin_dialog(self):
        with self._lock:
            if self._dialog or self._session.busy:
                return False
            self._dialog = True
            return True

    def _end_dialog(self):
        with self._lock:
            self._dialog = False

    # Only these public methods are exposed by pywebview.
    def state(self):
        with self._lock:
            r = self._result
            result = None if r is None else {
                "text": r.text, "metrics": format_metrics(r), "partial": r.partial,
                "cleanup_failed": r.cleanup_failed,
            }
            return {"revision": self._revision, "demo": self._demo, "configured": self._configured,
                    "access": self._access, "filename": self._path.name if self._path else None,
                    "busy": self._session.busy, "phase": self._phase, "status": self._status,
                    "result": result, "capabilities": capabilities()}

    def choose_video(self):
        if not self._begin_dialog():
            return False
        try:
            import webview
            selected = self._window.create_file_dialog(
                webview.FileDialog.OPEN,
                file_types=("Vídeos (*.mp4;*.mov;*.m4v;*.webm;*.mkv;*.avi;*.mpeg;*.mpg;*.wmv;*.flv;*.3gp)",))
            return bool(selected and len(selected) == 1 and self._select(selected[0]))
        except Exception:
            with self._lock:
                self._status = "No se pudo abrir el selector."
                self._changed()
            return False
        finally:
            self._end_dialog()

    def save_access(self, value):
        with self._lock:
            if self._demo or self._session.busy or not isinstance(value, str):
                return False
            try:
                self._store.save(Credential(value.strip()))
            except (CredentialError, OSError):
                return False
            self._refresh_access()
            self._changed()
            return True

    def analyze(self, prompt, data):
        with self._lock:
            if (self._dialog or self._session.busy or not (self._demo or self._configured)
                    or not self._path or not video_path(str(self._path))
                    or not isinstance(prompt, str) or not prompt.strip()):
                return False
            try:
                options = parse_options(data)
            except (ValueError, TypeError, KeyError):
                self._status = "Opciones no válidas. Revisa los valores."
                self._changed()
                return False
            self._phase = "starting"
            self._status = "Iniciando…"
            if not self._session.start(self._path, prompt, options):
                self._phase = "idle"
                self._status = "No se pudo iniciar el análisis."
                self._changed()
                return False
            self._result = None
            self._changed()
            return True

    def copy_result(self):
        with self._lock:
            if not self._result:
                return False
            try:
                import gi
                gi.require_version("Gtk", "3.0")
                from gi.repository import Gtk, Gdk, GLib
                text = self._result.text
                def copy():
                    clipboard = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD)
                    clipboard.set_text(text, -1)
                    clipboard.store()
                    return False
                GLib.idle_add(copy)
                self._status = "Resultado copiado."
            except Exception:
                self._status = "No se pudo copiar."
                self._changed()
                return False
            self._changed()
            return True

    def save_result(self):
        if not self._begin_dialog():
            return False
        try:
            with self._lock:
                result = self._result
            if result is None:
                return False
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename="resultado.md")
            if not selected or len(selected) != 1:
                return False
            path = Path(selected[0])
            if not path.is_absolute():
                return False
            if path.suffix.lower() not in {".md", ".txt"}:
                path = Path(str(path) + ".md")
            else:
                path = path.with_suffix(path.suffix.lower())
            exists = any(os.path.lexists(p) for p in (path, path.with_suffix(".json")))
            if exists and not self._window.create_confirmation_dialog(
                    "Reemplazar archivos", "¿Reemplazar el resultado y su archivo JSON?"):
                return False
            save_result(path.parent, path.stem, result, overwrite=exists, extension=path.suffix[1:])
            with self._lock:
                self._status = "Resultado y datos guardados."
                self._changed()
            return True
        except (ExportError, OSError, ValueError, TypeError):
            with self._lock:
                self._status = "No se pudo guardar el resultado y sus datos."
                self._changed()
            return False
        except Exception:
            with self._lock:
                self._status = "No se pudo abrir el diálogo de guardado."
                self._changed()
            return False
        finally:
            self._end_dialog()
