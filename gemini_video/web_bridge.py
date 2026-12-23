"""Narrow webview boundary. Paths enter only through native dialogs or native drops."""
from pathlib import Path
from threading import RLock
from threading import Thread
import hashlib
import hmac
import os
import secrets
import stat

from .credentials import ProfileCredential, CredentialError, CredentialEmptyError, CredentialFormatError, StorageError, CredentialStore
from .profiles import ProfileStore, MemoryProfiles
from .export import ExportError, save_result, metadata
from .archive import save_archive, open_archive, validate_document, same_source
from datetime import datetime, timezone
from .options import MODEL, FLASH, Options, capabilities, effective_options
from .catalog import CatalogError, Entry, catalog_message, list_models, filter_models
from .session import Session, demo_run, live_run
from .ui_text import format_metrics, error_message
from .report import import_text, ingest_generated_result, semantic_dto, ReportError, MAX_TEXT
from .report_fixtures import fixture
from .local_media import LocalMedia, source_digest

VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mpeg", ".mpg", ".wmv", ".flv", ".3gp"}


def fixture_models(_credential=None, scenario="default"):
    """Synthetic metadata only, shared by the offline WebView and browser."""
    names = {
        "default": (MODEL, FLASH, "synthetic-text"),
        "flash": (FLASH, "synthetic-text"),
        "text": ("synthetic-text",),
        "empty": (),
    }
    if scenario not in names:
        raise ValueError("Synthetic catalog failure")
    return filter_models({"name": "models/" + m, "supported_actions": ["generateContent"]}
                         for m in names[scenario])


def video_path(value):
    """Validate a local regular video file. Never accept a path from JS."""
    if not isinstance(value, str) or not value or not Path(value).is_absolute():
        return None
    try:
        path = Path(value).resolve(strict=True)
        return path if path.is_file() and path.suffix.lower() in VIDEO_SUFFIXES else None
    except (OSError, ValueError, RuntimeError):
        return None


def parse_options(data, input_type="video", allowed_models=(MODEL,)):
    if not isinstance(data, dict) or data.get("model") not in allowed_models:
        raise ValueError("Invalid model")
    if data["model"] != MODEL:
        if set(data) != {"model"}:
            raise ValueError("Unsupported model controls")
        options = Options(model=data["model"], mode=None, thinking=None, resolution=None, discovered=True)
        effective_options(options, input_type)
        return options
    required = ({"model", "thinking"} if input_type == "text"
                else {"model", "mode", "thinking", "resolution", "fps"})
    if (input_type not in {"text", "video"} or not isinstance(data, dict)
            or not required <= set(data) or set(data) - required - {"max_output_tokens"}):
        raise ValueError("Invalid options")
    options = Options(**data)
    effective_options(options, input_type)
    return options


class Bridge:
    def __init__(self, *, demo=False, store=None, dispatch=None, catalog_loader=None):
        self._lock = RLock()
        self._demo = demo
        self._store = store if store is not None else (MemoryProfiles() if demo else ProfileStore())
        self._dispatch = dispatch
        self._window = None
        self._path = None
        self._media = LocalMedia()
        self._media_section = None
        self._media_verified = False
        self._clip_transport = None
        self._clip_selection = None
        self._clip_token = None
        self._clip_active = False
        self._clip_source = None
        self._clip_invalid = False
        self._clip_document = None
        self._document_credentials = {}
        from .clip_export import ClipExport
        self._clip_export = ClipExport()
        self._result = None
        self._report_request = None
        self._clip_result = None
        self._report_results = {}
        self._saved_attempts = {}
        self._documents = {}
        self._document_attempts = {}
        self._dialog = False
        self._configured = False
        self._status = "Listo"
        self._phase = "idle"
        self._revision = 0
        self._profile_error = None
        self._catalog_loader = catalog_loader or (fixture_models if demo else list_models)
        self._catalog_entries = {}
        self._catalog_identities = {}
        self._identity_salt = secrets.token_bytes(32)
        self._catalog_epoch = 0
        self._catalog_loading = False
        self._catalog_status = ""
        self._refresh_access()
        self._session = Session(dispatch or (self._demo_dispatch if demo else live_run), self._schedule,
                                self._progress, self._done)

    @staticmethod
    def _demo_dispatch(path, prompt, options, progress):
        result = demo_run(path, prompt, options, progress)
        if prompt.startswith('Analiza solo el vídeo seleccionado como analista táctico de fútbol.'):
            from .clip_fixtures import demo_clip_result
            result = demo_clip_result(result)
        return result

    def _attach(self, window):
        self._window = window

    def _refresh_access(self):
        try:
            data = self._store.list() if self._store else {'profiles': [], 'selected': None}
            self._profiles = data['profiles']
            self._selected = data['selected']
            self._configured = self._selected is not None
            self._access = ('Proyecto seleccionado · Sin validación en línea.' if self._configured
                            else 'Selecciona un proyecto en Ajustes de acceso.')
        except (CredentialError, OSError):
            self._profiles, self._selected, self._configured = [], None, False
            self._access = 'La configuración de acceso no es segura o no está disponible.'

    def _changed(self):
        self._revision += 1

    def _identity(self, credential):
        if self._demo:
            return b"synthetic"
        return hmac.digest(self._identity_salt, credential.sdk_value().encode("utf-8", "surrogatepass"), hashlib.sha256)

    def _credential(self, ident):
        return None if self._demo else self._store.load_profile(ident)

    def _invalidate_request(self):
        self._catalog_epoch += 1
        self._catalog_loading = False
        self._catalog_status = ""

    def _forget_catalog(self, ident):
        self._catalog_entries.pop(ident, None)
        self._catalog_identities.pop(ident, None)

    def _check_identity(self, ident, credential):
        if ident in self._catalog_identities and not hmac.compare_digest(
                self._catalog_identities[ident], self._identity(credential)):
            self._forget_catalog(ident)
            self._invalidate_request()
            return False
        return True

    def _entry(self):
        return self._catalog_entries.get(self._selected) or Entry()

    def _catalog_state(self):
        return {**self._entry().public(), "loading": self._catalog_loading, "status": self._catalog_status}

    def select_model(self, model):
        with self._lock:
            if not self._selected or self._session.busy:
                return False
            if self._selected in self._catalog_identities:
                try:
                    if not self._check_identity(self._selected, self._credential(self._selected)):
                        self._changed()
                        return False
                except (CredentialError, OSError):
                    self._forget_catalog(self._selected)
                    self._invalidate_request()
                    self._changed()
                    return False
            entry = self._catalog_entries.get(self._selected)
            if entry is None:
                return model == MODEL
            ok = entry.select(model)
            if ok:
                self._changed()
            return ok

    def update_models(self):
        """Explicit discovery only. No generation or automatic refresh."""
        return self._update_models(self._catalog_loader)

    def _update_models(self, loader):
        with self._lock:
            if not self._selected or self._catalog_loading or self._session.busy:
                return False
            ident = self._selected
            try:
                credential = self._credential(ident)
                self._check_identity(ident, credential)
                identity = self._identity(credential)
            except Exception:
                self._forget_catalog(ident)
                self._invalidate_request()
                self._catalog_status = catalog_message("credential_store")
                self._changed()
                return False
            self._invalidate_request()
            epoch = self._catalog_epoch
            self._catalog_identities[ident] = identity
            self._catalog_loading = True
            self._catalog_status = "Consultando modelos del proyecto…"
            self._changed()

            def run():
                error = None
                try:
                    models = tuple(loader(credential))
                    from .options import MODEL_ID
                    if any(not isinstance(m, str) or not MODEL_ID.fullmatch(m) for m in models):
                        raise CatalogError("response")
                except CatalogError as exc:
                    error = exc.code
                    models = None
                except Exception:
                    error = "bridge"
                    models = None
                with self._lock:
                    if epoch != self._catalog_epoch or ident != self._selected:
                        return
                    try:
                        stored = self._store.list()
                        if stored["selected"] != ident or not any(p["id"] == ident for p in stored["profiles"]):
                            self._invalidate_request()
                            self._forget_catalog(ident)
                            self._refresh_access()
                            self._changed()
                            return
                        current_key = self._credential(ident)
                        if not self._check_identity(ident, current_key):
                            self._catalog_status = "La clave del proyecto cambió. Actualiza modelos de nuevo."
                            self._changed()
                            return
                    except Exception:
                        self._forget_catalog(ident)
                        self._invalidate_request()
                        self._catalog_status = catalog_message("credential_store")
                        self._changed()
                        return
                    self._catalog_loading = False
                    if models is None:
                        self._catalog_status = catalog_message(error)
                        if ident in self._catalog_entries:
                            self._catalog_status += " Se conserva el último catálogo válido de este proyecto."
                    else:
                        entry = self._catalog_entries.setdefault(ident, Entry())
                        entry.update(models)
                        self._catalog_status = ("Catálogo actualizado." if models
                                                else "No hay modelos compatibles en el catálogo.")
                    self._changed()
            try:
                Thread(target=run, name="model-catalog", daemon=True).start()
            except RuntimeError:
                self._catalog_loading = False
                self._catalog_status = catalog_message("bridge")
                self._changed()
                return False
            return True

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
        request = self._report_request
        if request is not None:
            self._report_request = None
            if error:
                self._clip_result = {'error': error_message(error) + (' No se pudo eliminar el archivo remoto.' if error[1] else ''), 'error_code': error[0], 'error_stage': getattr(error, 'stage', None), 'cleanup_failed': error[1], 'project': request['project'], 'model': request['model'], 'filename': request['filename']}
            else:
                try:
                    dto = semantic_dto(ingest_generated_result(result, request['kind'], duration_s=request['duration'], context=request['context'] or None))
                    self._clip_result = {'dto': dto, 'finish_reason': result.finish_reason, 'metrics': format_metrics(result), 'model': result.options.model, 'project': result.project_label, 'filename': request['filename'], 'cleanup_failed': result.cleanup_failed}
                    if request['kind'] == 'clip':
                        selection = request.get('selection')
                        self._clip_result['selection'] = selection
                        if selection and selection == self._clip_selection:
                            self._media_verified = same_source(request.get('source_identity'), self._clip_source)
                except (ReportError, ValueError, TypeError):
                    self._clip_result = {'error': 'La respuesta no cumple el contrato del informe. [response_contract]', 'error_code': 'response_contract', 'error_stage': 'response', 'raw': result.text, 'finish_reason': result.finish_reason, 'project': result.project_label, 'model': result.options.model, 'filename': request['filename'], 'metrics': format_metrics(result), 'cleanup_failed': result.cleanup_failed}
            if not error:
                try:
                    report = self._clip_result.get('dto', {}).get('report')
                    if report is None:
                        report = {'version': 1, 'sections': [{'id': 'raw-result', 'kind': request['kind'], 'source_text': result.text, 'partial': True}]}
                    envelope = {'format': 'gemini-video-result', 'version': 1, 'report': report,
                                'focus': request['focus'], 'provenance': {'created_at': request['created_at'], 'source_basename': request['filename'],
                                               'source_mtime': request['source_mtime'], 'half': request['half'], 'identity': request['identity'], 'metadata': metadata(result)}}
                    if request['kind'] == 'clip' and request.get('source_identity'):
                        envelope['provenance']['source_identity'] = request['source_identity']
                    attempts = self._saved_attempts.setdefault(request['kind'], [])
                    attempts.append((envelope, request['credential']))
                    self._clip_result['attempt_index'] = len(attempts) - 1
                except (ValueError, TypeError, ExportError):
                    pass
            try:
                if error:
                    attempt = {'result': None, 'error': self._clip_result['error'], 'request': {k: request[k] for k in ('project', 'model', 'created_at', 'half', 'identity', 'options')} | {'source_basename': request['filename']}, 'focus': request['focus']}
                else:
                    attempt = {'result': envelope, 'error': self._clip_result.get('error'), 'request': None, 'focus': request['focus']}
                    if self._clip_result.get('dto') or request['kind'] == 'clip':
                        token = self._register_document(request['kind'], {'origin': 'generated', 'report': envelope['report'], 'result': envelope})
                        self._clip_result['document_id'] = token
                        if request['kind'] == 'clip':
                            self._clip_document = token
                            self._document_credentials[token] = request['credential']
                            if not self._clip_result.get('dto'):
                                self._clip_result['dto'] = semantic_dto(envelope['report'])
                records = self._document_attempts.setdefault(request['kind'], [])
                records.append((attempt, request['credential']))
                self._clip_result['document_attempt_index'] = len(records) - 1
            except (ValueError, TypeError, UnboundLocalError):
                pass
            self._report_results[request['kind']] = self._clip_result
            self._status = 'Análisis finalizado.' if not error else 'Error en el análisis.'
            self._changed()
            return
        if error:
            code, cleanup = error
            self._status = error_message(error)
            if cleanup:
                self._status += " No se pudo eliminar el archivo remoto."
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

    def remove_video(self):
        with self._lock:
            if self._session.busy or self._dialog or self._path is None:
                return False
            self._path = None
            self._status = "Vídeo retirado · Entrada de texto."
            self._changed()
            return True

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
                    "access": self._access, "profiles": self._profiles, "selected": self._selected,
                    "profile_error": self._profile_error, "filename": self._path.name if self._path else None,
                    "busy": self._session.busy, "phase": self._phase, "status": self._status,
                    "result": result, "capabilities": capabilities(), "catalog": self._catalog_state()}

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

    def media_state(self, kind):
        if kind not in ('clip', 'partidos', 'jugador'):
            return None
        with self._lock:
            state = self._media.state()
            if kind != self._media_section:
                return {'filename': None, 'duration': None, 'busy': state['busy'],
                        'status': 'Selecciona un vídeo para esta sección.', 'progress': None}
            state['verified'] = self._media_verified
            if kind == 'clip':
                state['selection'] = self._clip_selection
                expected = self._clip_expected()
                state['association'] = ('verified' if state['verified'] else
                                        'mismatch' if expected and self._clip_source and not same_source(expected, self._clip_source)
                                        else 'unknown')
                state['association_basis'] = expected['basis'] if expected else None
                state['preview_url'] = None
                state['source_changed'] = self._clip_invalid or not self._media.unchanged()
                if state['source_changed']:
                    state['status'] = 'El archivo cambió. Selecciónalo de nuevo.'
                    state['verified'] = self._media_verified = False
                    if self._clip_transport:
                        self._clip_transport.revoke()
                    return state
                if self._clip_transport and self._clip_selection:
                    try:
                        state['preview_url'] = self._clip_transport.url(self._clip_token)
                    except (ValueError, PermissionError, OSError):
                        state['status'] = 'El archivo cambió. Selecciónalo de nuevo.'
                        state['verified'] = self._media_verified = False
            return state

    def _select_clip_or_media(self, kind, path):
        # Called only by native file dialogs or the GTK drag-data signal.
        with self._lock:
            if self._session.busy or self._media.state()['busy']:
                raise ValueError('Busy')
            self._media.select(path)
            if self._clip_transport:
                self._clip_transport.revoke()
            self._clip_selection = self._clip_token = None
            self._clip_source = None
            self._clip_invalid = False
            self._media_section = kind
            self._media_verified = False
            if kind == 'clip':
                try:
                    self._clip_source = source_digest(self._media.fd)
                except (ValueError, OSError):
                    if self._clip_transport: self._clip_transport.revoke()
                    self._media.clear(); self._media_section = None
                    raise ValueError('Cannot identify source') from None
                if self._clip_transport:
                    self._clip_token = self._clip_transport.select(self._media)
                self._clip_selection = secrets.token_urlsafe(18)
                self._media_verified = same_source(self._clip_expected(), self._clip_source)
            return self.media_state(kind)

    def _native_clip_drop(self, path):
        with self._lock:
            if not self._clip_active or self._dialog:
                return False
            try:
                self._select_clip_or_media('clip', path)
                self._changed()
                return True
            except Exception:
                self._status = 'No se pudo leer el vídeo soltado.'
                self._changed()
                return False

    def clip_view(self, active):
        if type(active) is not bool:
            return False
        with self._lock:
            self._clip_active = active
            if not active and self._media_section == 'clip':
                if self._clip_transport:
                    self._clip_transport.revoke()
                self._clip_selection = self._clip_token = None
                self._clip_source = None
                self._clip_invalid = False
                self._media.clear()
                self._media_section = None
                self._media_verified = False
                self._changed()
            return True

    def clear_clip_media(self):
        with self._lock:
            if self._session.busy or self._dialog or self._media_section != 'clip':
                return False
            if self._clip_transport:
                self._clip_transport.revoke()
            self._clip_selection = self._clip_token = None
            self._clip_source = None
            self._clip_invalid = False
            self._media.clear()
            self._media_section = None
            self._media_verified = False
            self._changed()
            return True

    def choose_media(self, kind):
        if kind not in ('clip', 'partidos', 'jugador') or self._media.state()['busy'] or not self._begin_dialog():
            return {'error': 'No se puede seleccionar un vídeo ahora.'}
        try:
            self._media.stop_player()
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.OPEN,
                file_types=('Vídeo MP4 o MOV (*.mp4;*.mov;*.m4v)',))
            if not selected:
                return {'cancelled': True}
            if len(selected) != 1:
                raise ValueError('Invalid selection')
            return self._select_clip_or_media(kind, selected[0])
        except Exception:
            return {'error': 'No se pudo leer el vídeo seleccionado o su duración.'}
        finally:
            self._end_dialog()

    def _clip_expected(self):
        entry = self._documents.get(self._clip_document)
        if not entry or entry[0] != 'clip': return None
        current = entry[1]['current']
        return (current.get('result') or {}).get('provenance', {}).get('source_identity') or current.get('source_identity')

    def _check_clip_source(self, fd=None, *, require_association=False, match_document=True):
        try:
            if not self._clip_source or self._clip_invalid: return False
            if not self._media.unchanged():
                self._clip_invalid = True
                return False
            actual = source_digest(self._media.fd if fd is None else fd)
            if not same_source(actual, self._clip_source):
                self._clip_invalid = True
                return False
            expected = self._clip_expected() if match_document else None
            return (same_source(actual, self._clip_source)
                    and (not require_association or self._media_verified)
                    and (not expected or same_source(actual, expected)))
        except (ValueError, OSError):
            self._clip_invalid = True
            return False

    def activate_clip_document(self, document_id):
        """Associate only the backend-owned document selected by the user."""
        with self._lock:
            entry = self._documents.get(document_id) if isinstance(document_id, str) else None
            if not entry or entry[0] != 'clip': return False
            self._clip_document = document_id
            self._media_verified = bool(self._clip_expected() and self._check_clip_source())
            self._media.stop_player()
            return True

    def verify_clip_source(self, selection):
        """Rehash immediately before an evidence seek."""
        with self._lock:
            ok = (self._media_section == 'clip' and selection == self._clip_selection
                  and self._check_clip_source(require_association=True))
            if not ok: self._media_verified = False
            return bool(ok)

    def clip_export_state(self):
        return self._clip_export.state()

    def cancel_clip_export(self):
        return self._clip_export.cancel()

    def export_clip(self, document_id, choices, current_chart, pdf_charts, selection=None,
                    indexes=None, lineage_id=None, view_state=None):
        """Export a backend-owned report through a native save dialog."""
        from .clip_export import FORMATS, validate_charts, validate_view_state, report_texts
        if not self._begin_dialog(): return {'error': 'No se puede exportar ahora.'}
        try:
            with self._lock:
                entry = self._documents.get(document_id) if isinstance(document_id, str) else None
                if (not entry or entry[0] != 'clip' or document_id != self._clip_document or self._clip_export.busy
                        or not isinstance(choices, list) or not choices or len(choices) > len(FORMATS)
                        or any(not isinstance(c, str) or c not in FORMATS for c in choices)
                        or len(set(choices)) != len(choices)):
                    raise ValueError()
                document = entry[1]
                records = self._document_attempts.get('clip', [])
                if indexes is None: indexes = []
                if (not isinstance(indexes, list) or len(indexes) > 100 or
                    any(type(i) is not int or not 0 <= i < len(records) for i in indexes) or
                    len(set(indexes)) != len(indexes)): raise ValueError()
                previous = document['attempts']
                if lineage_id and lineage_id != document_id:
                    lineage = self._documents.get(lineage_id)
                    if not lineage or lineage[0] != 'clip': raise ValueError()
                    previous = lineage[1]['attempts']
                document = dict(document, attempts=previous + [records[i][0] for i in indexes])
                section = document['current']['report']['sections'][0]
                view_state = validate_view_state(view_state, section.get('advanced_clip') or {})
                dto = semantic_dto(document['current']['report'])
                available = {k for k,v in dto.get('clip_visualizations', {}).get(section['id'], {}).items() if v}
                if 'V03' in available and section['advanced_clip'].get('passes'):
                    available.add('V08')  # The pass sequence also works without event locations.
                charts = validate_charts([current_chart] if current_chart else [], available)
                pdf_charts = validate_charts(pdf_charts, available, snapshots=True)
                if ('png' in choices or 'svg' in choices) and not charts: raise ValueError()
                if 'pdf' in choices and available and not pdf_charts: raise ValueError()
                if {'charts_png', 'charts_svg'} & set(choices) and not pdf_charts: raise ValueError()
                report, extra = report_texts(section)
                if 'extra' in choices and not extra: raise ValueError()
                duration = self._media.state()['duration']
                source = None
                if 'original' in choices:
                    if selection != self._clip_selection or not self._check_clip_source(require_association=True):
                        return {'error': 'Verifica el vídeo correspondiente al informe.'}
                    source = {'fd': self._media.fd, 'identity': dict(self._clip_source),
                              'suffix': {'video/mp4': '.mp4', 'video/quicktime': '.mov', 'video/x-m4v': '.m4v'}[self._media.mime_type]}
                credentials = [self._document_credentials.get(document_id)] + [records[i][1] for i in indexes]
                if self._selected: credentials.append(self._credential(self._selected))
                class Credentials:
                    def redact(self, text):
                        for c in credentials:
                            if c: text = c.redact(text)
                        return text
                from .archive import encode_archive
                encode_archive(document, Credentials())
                count = max(2, len(choices)) if {'charts_png', 'charts_svg'} & set(choices) else len(choices)
                extension = ('.zip' if count > 1 else
                             {'pdf':'.pdf','report':'.md','extra':'.md','png':'.png','svg':'.svg',
                              'original':source['suffix'] if source else '.mp4','json':'.json'}[choices[0]])
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename='clips' + extension)
            if not selected: return {'cancelled': True}
            if len(selected) != 1: raise ValueError()
            path = Path(selected[0])
            if not path.suffix: path = path.with_suffix(extension)
            if path.suffix.lower() != extension: raise ValueError()
            with self._lock:
                if source and (selection != self._clip_selection or not self._check_clip_source(require_association=True)):
                    return {'error': 'El vídeo cambió. Verifícalo de nuevo.'}
                if source: source['fd'] = self._media.fd
                started = self._clip_export.start(path, document, choices, charts, pdf_charts, source, Credentials(), view_state)
            return {'started': True} if started else {'error': 'Ya hay una exportación en curso.'}
        except Exception:
            return {'error': 'No se pudo preparar la exportación. Comprueba la selección y el destino.'}
        finally:
            self._end_dialog()

    def verify_media(self, kind, verified, selection=None):
        with self._lock:
            if (kind != self._media_section or type(verified) is not bool
                    or kind == 'clip' and selection is not None and selection != self._clip_selection):
                return False
            if kind == 'clip' and verified:
                if not self._check_clip_source(): return False
                if self._clip_document and not self._clip_expected():
                    # Preserve the unknown original association and record this assertion separately.
                    current = self._documents[self._clip_document][1]['current']
                    current['source_identity'] = dict(self._clip_source, basis='user_confirmed')
                elif self._clip_expected() and not same_source(self._clip_expected(), self._clip_source):
                    return False
            self._media_verified = verified
            return True

    def play_media(self, kind, seconds, event=False):
        with self._lock:
            if (self._dialog or kind != self._media_section or type(event) is not bool
                    or event and not self._media_verified):
                return False
            if kind == 'clip' and event and not self._check_clip_source(require_association=True):
                self._media_verified = False
                return False
            return self._media.play(seconds)

    def stop_media(self, kind):
        if kind != self._media_section:
            return False
        self._media.stop_player()
        return True

    def trim_media(self, kind, start, end):
        if kind not in ('partidos', 'jugador') or kind != self._media_section or not self._begin_dialog():
            return {'error': 'Esta sección no permite recortes.'}
        try:
            from .local_media import valid_range
            if not valid_range(start, end, self._media.state()['duration']):
                return {'error': 'Revisa el inicio y el fin en segundos del archivo.'}
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename='recorte.mp4')
            if not selected: return {'cancelled': True}
            if len(selected) != 1 or not self._media.start(selected[0], start, end):
                return {'error': 'Elige un destino MP4 válido.'}
            return {'started': True}
        except Exception:
            return {'error': 'No se pudo iniciar el recorte.'}
        finally:
            self._end_dialog()

    def compile_media(self, kind, ranges):
        if kind not in ('partidos', 'jugador') or kind != self._media_section or not self._begin_dialog():
            return {'error': 'Esta sección no permite compilaciones.'}
        try:
            from .local_media import valid_compilation
            if not valid_compilation(ranges, self._media.state()['duration']):
                return {'error': 'Revisa los intervalos; máximo 20 y una hora en total.'}
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename='compilacion.mp4')
            if not selected: return {'cancelled': True}
            if len(selected) != 1 or not self._media.start_compilation(selected[0], ranges):
                return {'error': 'Elige un destino MP4 válido.'}
            return {'started': True}
        except Exception:
            return {'error': 'No se pudo iniciar la compilación.'}
        finally:
            self._end_dialog()

    def cancel_trim(self, kind):
        return kind in ('partidos', 'jugador') and kind == self._media_section and self._media.cancel()

    def _register_document(self, kind, current, attempts=()):
        doc = validate_document({'format': 'gemini-video-document', 'version': 1, 'current': current, 'attempts': list(attempts)})
        if doc['current']['report']['sections'][0]['kind'] != kind: raise ValueError()
        token = secrets.token_urlsafe(24)
        self._documents[token] = (kind, doc)
        return token

    def report_fixture(self, kind):
        try:
            if kind == 'clip':
                from .clip_fixtures import advanced_clip_dto
                dto = advanced_clip_dto()
            else:
                dto = fixture(kind)
            dto['document_id'] = self._register_document(kind, {'origin': 'example', 'report': dto['report'], 'result': None})
            return dto
        except (ValueError, ReportError):
            return None

    def choose_report(self, kind):
        """Read only a single file explicitly selected in the native dialog."""
        if kind not in ('clip', 'partidos', 'jugador') or not self._begin_dialog():
            return {'error': 'No se pudo abrir el informe.'}
        try:
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.OPEN,
                file_types=('Informes (*.json;*.txt;*.md)',))
            if not selected:
                return {'cancelled': True}
            if len(selected) != 1:
                raise ValueError('Invalid selection')
            path = Path(selected[0])
            if not path.is_absolute() or path.suffix.lower() not in ('.json', '.txt', '.md'):
                raise ValueError('Invalid selection')
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
            with os.fdopen(fd, 'rb') as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ValueError('Not a regular file')
                data = stream.read(MAX_TEXT * 4 + 1)
            if len(data) > MAX_TEXT * 4:
                raise ValueError('Too large')
            dto = semantic_dto(import_text(data.decode('utf-8'), kind, partial=(kind == 'partidos' and path.suffix.lower() == '.md')))
            dto['document_id'] = self._register_document(kind, {'origin': 'imported', 'report': dto['report'], 'result': None})
            return dto
        except Exception:
            return {'error': 'No se pudo leer o validar el informe seleccionado.'}
        finally:
            self._end_dialog()

    def save_access(self, value):
        # Legacy single-key configuration is deliberately unavailable in this UI.
        return False

    def profile_action(self, action, ident=None, name=None, key=None):
        with self._lock:
            self._profile_error = None
            if self._store is None or (self._demo and key is not None):
                self._profile_error = 'profile_state'
                self._changed()
                return False
            def credential():
                return ProfileCredential(key)

            try:
                if action == 'add':
                    if self._demo:
                        self._store.add(name)
                    else:
                        self._store.add(name, credential())
                elif action == 'select':
                    self._store.select(ident or None)
                elif action == 'rename':
                    self._store.rename(ident, name)
                elif action == 'replace' and not self._demo:
                    self._store.replace(ident, credential())
                elif action == 'delete':
                    self._store.delete(ident)
                else:
                    self._profile_error = 'profile_state'
                    self._changed()
                    return False
                self._refresh_access()
                if action == 'select':
                    self._invalidate_request()
                    if self._selected in self._catalog_identities:
                        try:
                            self._check_identity(self._selected, self._credential(self._selected))
                        except (CredentialError, OSError):
                            self._forget_catalog(self._selected)
                if action in ('replace', 'delete'):
                    self._forget_catalog(ident)
                    if self._selected == ident or action == 'delete':
                        self._invalidate_request()
                self._changed()
                return True
            except CredentialEmptyError:
                self._profile_error = 'key_empty'
            except CredentialFormatError:
                self._profile_error = 'key_format'
            except (StorageError, OSError):
                self._profile_error = 'storage_permissions'
            except (CredentialError, TypeError, AttributeError, ValueError):
                self._profile_error = 'profile_state'
            self._changed()
            return False

    def analyze(self, prompt, data):
        with self._lock:
            if (self._dialog or self._session.busy or not self._configured
                    or self._path is not None and not video_path(str(self._path))
                    or not isinstance(prompt, str) or not prompt.strip()):
                return False
            try:
                options = parse_options(data, "video" if self._path is not None else "text",
                                        self._entry().available())
                if options.model != self._entry().selected:
                    raise ValueError("Model not selected")
            except (ValueError, TypeError, KeyError):
                self._status = "Opciones no válidas. Revisa los valores."
                self._changed()
                return False
            profile = next((p for p in self._profiles if p['id'] == self._selected), None)
            if not profile:
                return False
            try:
                credential = self._store.load_profile(profile['id']) if not self._demo else None
                if not self._check_identity(profile['id'], credential):
                    self._status = "La clave del proyecto cambió. Revisa el modelo seleccionado."
                    self._changed()
                    return False
            except (CredentialError, OSError):
                self._status = 'No se pudo cargar la clave del proyecto seleccionado.'
                self._changed()
                return False
            dispatch = self._dispatch or (demo_run if self._demo else
                lambda path, prompt, options, progress: live_run(path, prompt, options, progress, credential=credential))
            self._phase = "starting"
            self._status = "Iniciando…"
            label = credential.redact(profile['name']) if credential else profile['name']
            if not self._session.start(self._path, prompt, options, dispatch=dispatch, project_label=label):
                self._phase = "idle"
                self._status = "No se pudo iniciar el análisis."
                self._changed()
                return False
            self._result = None
            self._changed()
            return True

    def clip_result(self):
        with self._lock:
            return {'busy': self._report_request is not None, 'result': self._clip_result, 'status': self._status}

    def report_result(self, kind):
        with self._lock:
            if kind not in ('clip', 'partidos', 'jugador'): return None
            return {'busy': self._report_request is not None and self._report_request['kind'] == kind, 'result': self._report_results.get(kind), 'status': self._status}

    def analyze_clip(self, context, instruction, data, tracking=False):
        if type(tracking) is not bool: return False
        return self.analyze_report('clip', context, instruction, data, tracking=tracking)

    def analyze_report(self, kind, context, instruction, data, half=None, identity=None, tracking=False):
        """One explicit generation for one selected source and section."""
        if kind not in ('clip', 'partidos', 'jugador') or (kind == 'partidos' and half not in ('first', 'second')) or (kind == 'clip' and half is not None):
            return False
        if kind == 'jugador':
            if not isinstance(identity, dict) or set(identity) != {'name', 'team', 'jersey', 'position'} or any(not isinstance(v, str) or len(v) > 120 or any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in v) for v in identity.values()) or not identity['name'].strip() or not isinstance(context, str): return False
            context = 'Jugador: ' + identity['name'].strip() + ''.join(' · ' + k + ': ' + identity[k].strip() for k in ('team', 'jersey', 'position') if identity[k].strip()) + '\n' + context
        if kind == 'partidos':
            if not isinstance(context, str): return False
            context = ('Primera mitad' if half == 'first' else 'Segunda mitad') + ' · ' + context

        with self._lock:
            media = self._media.state()
            if (self._dialog or self._session.busy or media['busy'] or self._media_section != kind
                    or not media['filename'] or not self._configured
                    or not isinstance(context, str) or not isinstance(instruction, str)
                    or len(context) > 20000 or len(instruction) > 20000
                    or any((ord(c) < 32 and c not in '\n\r\t') or 0xD800 <= ord(c) <= 0xDFFF for c in context + instruction)):
                return False
            context = context if context.strip() else ''
            original_instruction = instruction
            instruction = instruction if instruction.strip() else ''
            try:
                options = parse_options(data, 'video', self._entry().available())
                if options.model != self._entry().selected:
                    return False
                profile = next(p for p in self._profiles if p['id'] == self._selected)
                credential = self._credential(profile['id'])
                if not self._check_identity(profile['id'], credential):
                    return False
                if kind == 'clip' and not self._check_clip_source(match_document=False):
                    return False
                source = self._media.duplicate_for_upload()
            except (ValueError, TypeError, KeyError, StopIteration, CredentialError, OSError):
                return False
            dispatch = self._dispatch or (self._demo_dispatch if self._demo else
                lambda path, prompt, options, progress: live_run(path, prompt, options, progress, credential=credential))
            source_identity = dict(self._clip_source) if kind == 'clip' else None
            def run(path, prompt, opts, progress):
                try:
                    result = dispatch(path, prompt, opts, progress)
                    if source_identity and not same_source(source_digest(source.fd), source_identity):
                        from .worker import WorkerError
                        raise WorkerError('worker_failed')
                    return result
                finally:
                    source.close()
            label = credential.redact(profile['name']) if credential else profile['name']
            try:
                source_mtime = datetime.fromtimestamp(os.fstat(source.fd).st_mtime, timezone.utc).isoformat()
            except (OSError, OverflowError, ValueError):
                source_mtime = None
            self._report_request = {'kind': kind, 'duration': media['duration'], 'context': context, 'filename': media['filename'], 'project': label, 'model': options.model, 'half': half, 'identity': dict(identity) if kind == 'jugador' else None, 'created_at': datetime.now(timezone.utc).isoformat(), 'source_mtime': source_mtime, 'credential': credential, 'options': effective_options(options, 'video'), 'focus': original_instruction, 'selection': self._clip_selection if kind == 'clip' else None}
            if source_identity: self._report_request['source_identity'] = source_identity
            self._clip_result = None
            self._report_results.pop(kind, None)
            self._phase, self._status = 'starting', 'Iniciando análisis de clip…'
            try:
                started = self._session.start_report(source, kind, context, options,
                                                     instruction=instruction, dispatch=run, project_label=label, tracking=tracking)
            except (ReportError, ValueError, TypeError):
                started = False
            if not started:
                source.close()
                self._report_request = None
                self._phase = 'idle'
                return False
            self._changed()
            return True

    def save_document(self, kind, document_id, indexes, lineage_id=None):
        if kind not in ('clip', 'partidos', 'jugador') or not isinstance(document_id, str) or not isinstance(indexes, list) or len(indexes) > 100 or any(type(i) is not int for i in indexes) or len(set(indexes)) != len(indexes) or not self._begin_dialog():
            return {'error': 'No se puede guardar el documento.'}
        try:
            with self._lock:
                stored_kind, base = self._documents[document_id]
                records = self._document_attempts.get(kind, [])
                if stored_kind != kind or any(i < 0 or i >= len(records) for i in indexes): raise ValueError()
                previous = base['attempts']
                if lineage_id is not None and lineage_id != document_id:
                    lineage_kind, lineage = self._documents[lineage_id]
                    if lineage_kind != kind: raise ValueError()
                    previous = lineage['attempts']
                document = dict(base, attempts=previous + [records[i][0] for i in indexes])
                # Refuse the whole document if any selected credential appears anywhere in it.
                credentials = [record[1] for record in records if record[1]]
                selected_credential = self._credential(self._selected) if self._selected else None
                if selected_credential: credentials.append(selected_credential)
            class Credentials:
                def redact(self, text):
                    for credential in credentials: text = credential.redact(text)
                    return text
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename='informe.gemini.json')
            if not selected: return {'cancelled': True}
            if len(selected) != 1: raise ValueError()
            path = Path(selected[0])
            if not path.suffix: path = path.with_suffix('.json')
            save_archive(path, document, Credentials())
            return {'saved': True}
        except Exception:
            return {'error': 'No se pudo guardar. Comprueba los datos y que el archivo no exista.'}
        finally:
            self._end_dialog()

    def save_attempt(self, kind, index):
        """Save only a backend-owned attempt, never a renderer-supplied path or report."""
        if kind not in ('clip', 'partidos', 'jugador') or type(index) is not int or not self._begin_dialog():
            return {'error': 'No se puede guardar el intento.'}
        try:
            with self._lock:
                attempts = self._saved_attempts.get(kind, [])
                if index < 0 or index >= len(attempts): raise ValueError()
                envelope, credential = attempts[index]
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename='resultado.gemini.json')
            if not selected: return {'cancelled': True}
            if len(selected) != 1: raise ValueError()
            path = Path(selected[0])
            if not path.suffix: path = path.with_suffix('.json')
            save_archive(path, envelope, credential)
            return {'saved': True}
        except Exception:
            return {'error': 'No se pudo guardar. Comprueba los datos y que el archivo no exista.'}
        finally:
            self._end_dialog()

    def open_saved_result(self, kind):
        if kind not in ('clip', 'partidos', 'jugador') or not self._begin_dialog():
            return {'error': 'No se puede abrir el resultado.'}
        try:
            import webview
            selected = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=('Resultados (*.json)',))
            if not selected: return {'cancelled': True}
            if len(selected) != 1: raise ValueError()
            envelope = open_archive(selected[0])
            if envelope['format'] == 'gemini-video-result':
                doc = {'format': 'gemini-video-document', 'version': 1, 'current': {'origin': 'generated', 'report': envelope['report'], 'result': envelope}, 'attempts': []}
            else: doc = envelope
            from .clip_structure import recover_saved_document
            doc = recover_saved_document(doc)
            token = self._register_document(kind, doc['current'], doc['attempts'])
            self.verify_media(kind, False)
            self.stop_media(kind)
            return {'document': doc, 'document_id': token, 'dto': semantic_dto(doc['current']['report'])}
        except Exception:
            return {'error': 'No se pudo leer o validar el resultado seleccionado.'}
        finally:
            self._end_dialog()

    def save_player_card(self, report, identity):
        if not self._begin_dialog(): return {'error': 'No se puede guardar ahora.'}
        try:
            import webview
            from .player_card import save_card
            selected = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename='jugador.svg')
            if not selected: return {'cancelled': True}
            if len(selected) != 1: raise ValueError('Invalid destination')
            path = Path(selected[0])
            if not path.suffix: path = path.with_suffix('.svg')
            credential = self._credential(self._selected) if self._selected else None
            save_card(path, report, identity, credential)
            return {'saved': True}
        except Exception:
            return {'error': 'No se pudo guardar la tarjeta. Comprueba el nombre y que el archivo no exista.'}
        finally:
            self._end_dialog()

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
