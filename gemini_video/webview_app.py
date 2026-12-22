"""GTK WebKit shell with a confined, descriptor-only Clips media endpoint."""
from pathlib import Path
import base64
import hashlib
import json
import logging
import re
from threading import Thread
from urllib.parse import urlsplit, unquote_to_bytes
import os
import time

from .web_bridge import Bridge
from .clip_stream import ClipTransport, MediaServer

BRIDGE_METHODS = frozenset({
    'state', 'select_model', 'update_models', 'remove_video', 'choose_video',
    'media_state', 'clip_view', 'clear_clip_media', 'choose_media', 'verify_media',
    'play_media', 'stop_media', 'trim_media', 'compile_media', 'cancel_trim',
    'report_fixture', 'choose_report', 'save_access', 'profile_action', 'analyze',
    'clip_result', 'report_result', 'analyze_clip', 'analyze_report', 'save_document',
    'save_attempt', 'open_saved_result', 'save_player_card', 'copy_result', 'save_result',
    'activate_clip_document', 'verify_clip_source', 'export_clip', 'clip_export_state', 'cancel_clip_export',
    'pywebviewEventHandler', 'pywebviewMoveWindow', 'pywebviewAsyncCallback',
    '_pywebviewAlert',
})


def bridge_message(raw):
    """Reject private attributes and unexpected pywebview dispatch names."""
    if not isinstance(raw, str) or len(raw) > 16_000_000:
        return None
    try:
        body = json.loads(raw)
        if (not isinstance(body, dict) or set(body) != {'funcName', 'params', 'id'}
                or body['funcName'] not in BRIDGE_METHODS
                or not isinstance(body['id'], str)
                or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', body['id'])):
            return None
        if body['funcName'] == 'pywebviewEventHandler':
            # pywebview adds paths from its native drag state. Never trust a
            # renderer-supplied path, even if it supplies the same filename.
            files = body.get('params', {}).get('event', {}).get('dataTransfer', {}).get('files', [])
            for file in files:
                if isinstance(file, dict):
                    file.pop('pywebviewFullPath', None)
        return body
    except (ValueError, TypeError, AttributeError):
        return None


def html_document(media_origin=None):
    assets = Path(__file__).parent / "web"
    template = (assets / "index.html").read_text(encoding="utf-8")
    style = "\n".join((assets / name).read_text(encoding="utf-8")
                      for name in ("style.css", "clip_visuals.css"))
    script = "'use strict';\n" + "\n".join((assets / name).read_text(encoding="utf-8")
                                          for name in ("clip_visuals.js", "app.js"))
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    if media_origin is not None:
        # Only the native server supplies this value.
        if not re.fullmatch(r'http://127\.0\.0\.1:[0-9]{1,5}', media_origin):
            raise ValueError('Invalid media origin')
        template = template.replace("frame-src 'none'", "frame-src 'none'; media-src " + media_origin)
    return template.replace("/*SCRIPT_HASH*/", digest).replace("/*STYLE*/", style).replace("/*SCRIPT*/", script)


def native_drop_path(uris):
    if not isinstance(uris, (tuple, list)) or len(uris) != 1:
        return None
    try:
        uri = urlsplit(uris[0])
        if uri.scheme != 'file' or uri.netloc or uri.query or uri.fragment:
            return None
        path = os.fsdecode(unquote_to_bytes(uri.path))
        return path if os.path.isabs(path) and '\x00' not in path else None
    except (ValueError, TypeError):
        return None


def install_gtk_guards(bridge, server):
    """Constrain navigation before WebKit loads and handle native GTK drops.

    GTK's script-message handler is shared by frames. Clips uses a video in the
    trusted main document and permits no frames or other document navigation.
    """
    from webview.platforms.gtk import BrowserView, webkit
    original_navigation = BrowserView.on_navigation
    original_drop = BrowserView.on_drag_data
    original_message = BrowserView.on_js_bridge_call
    original_context = webkit.WebContext.new_ephemeral
    logger = logging.getLogger('pywebview')
    pending_drops = {}
    bridge._gtk_pending_drops = pending_drops

    class CapabilityFilter(logging.Filter):
        def filter(self, record):
            message = record.getMessage()
            redacted = re.sub(r'/(app|media)/[0-9a-f]{64}', r'/\1/[redacted]', message)
            if redacted != message:
                record.msg, record.args = redacted, ()
            return True

    log_filter = CapabilityFilter()
    logger.addFilter(log_filter)

    def sandboxed_context():
        context = original_context()
        context.set_sandbox_enabled(True)
        if not context.get_sandbox_enabled():
            raise RuntimeError('WebKit sandbox unavailable')
        return context

    def navigation(view, webview, decision, kind):
        if kind in (webkit.PolicyDecisionType.NAVIGATION_ACTION, webkit.PolicyDecisionType.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            same_document = uri == server.app_url or (
                isinstance(uri, str) and uri.startswith(server.app_url + '#')
                and re.fullmatch(r'[A-Za-z0-9_-]{1,128}', uri[len(server.app_url) + 1:]))
            if kind != webkit.PolicyDecisionType.NAVIGATION_ACTION or not same_document:
                decision.ignore()
                return True
            return False
        return original_navigation(view, webview, decision, kind)

    def message(view, manager, result):
        body = bridge_message(result.get_js_value().to_string())
        if body is None:
            return
        if body['funcName'] == 'pywebviewEventHandler':
            from webview.util import js_bridge_call
            try:
                js_bridge_call(view.pywebview_window, body['funcName'], body['params'], body['id'])
            except (KeyError, TypeError, AttributeError):
                pass
        else:
            original_message(view, manager, result)

    def drop(view, widget, context, x, y, data, info, timestamp):
        result = original_drop(view, widget, context, x, y, data, info, timestamp)
        # GTK can request URI data during drag motion with coordinates (0, 0).
        # Only accept data requested by an actual drop at a known position.
        pending = pending_drops.pop(context, None)
        if (view.pywebview_window is not bridge._window or not bridge._clip_active
                or not pending or time.monotonic() - pending[2] > 5):
            return result
        x, y = pending[:2]
        path = native_drop_path(data.get_uris())
        if path:
            def accept():
                try:
                    # Check the actual drop target in the trusted main document.
                    target = bridge._window.evaluate_js(
                        "!!document.elementFromPoint(%d,%d)?.closest('#clip-drop')" % (x, y))
                    if target:
                        bridge._native_clip_drop(path)
                except Exception:
                    pass
            Thread(target=accept, name='native-clip-drop', daemon=True).start()
        return result

    BrowserView.on_navigation = navigation
    BrowserView.on_drag_data = drop
    BrowserView.on_js_bridge_call = message
    webkit.WebContext.new_ephemeral = staticmethod(sandboxed_context)
    def restore():
        BrowserView.on_navigation = original_navigation
        BrowserView.on_drag_data = original_drop
        BrowserView.on_js_bridge_call = original_message
        webkit.WebContext.new_ephemeral = original_context
        logger.removeFilter(log_filter)
    return restore


def create_window(*, demo=False, bridge=None):
    import webview
    from webview.dom import DOMEventHandler
    from webview.platforms.gtk import BrowserView, Gdk

    bridge = bridge or Bridge(demo=demo)
    server = MediaServer()
    bridge._clip_transport = ClipTransport(server)
    restore = install_gtk_guards(bridge, server)
    try:
        server.start(html_document(server.origin))
        webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
        webview.settings["ALLOW_FILE_URLS"] = False
        window = webview.create_window("Gemini Video Playground", url=server.app_url,
                                       js_api=bridge, width=1180, height=800, min_size=(380, 420))
        bridge._attach(window)

        def native_drop_signal():
            native = BrowserView.instances[window.uid]
            def on_drop(widget, context, x, y, timestamp):
                if bridge._clip_active:
                    bridge._gtk_pending_drops.clear()
                    bridge._gtk_pending_drops[context] = (x, y, time.monotonic())
                    widget.drag_get_data(context, Gdk.Atom.intern('text/uri-list', False), timestamp)
                return False
            native.webview.connect('drag-drop', on_drop)

        def loaded():
            element = window.dom.get_element("#drop")
            if element:
                element.on("dragover", DOMEventHandler(lambda event: None, prevent_default=True))
                element.on("drop", DOMEventHandler(bridge._drop, prevent_default=True))
            reports = window.dom.get_element("#report-view")
            if reports:
                # Keep GTK's native URI-list delivery enabled for the Clips drop
                # target. The DOM callback never accepts a path.
                reports.on("dragover", DOMEventHandler(lambda event: None, prevent_default=True))
                reports.on("drop", DOMEventHandler(lambda event: None, prevent_default=True))

        def closing():
            with bridge._lock:
                if bridge._session.busy or bridge._dialog or bridge._media.state()["busy"] or bridge._clip_export.busy:
                    return False
                bridge._media.close()
                server.close()
                return True

        window.events.before_show += native_drop_signal
        window.events.loaded += loaded
        window.events.closing += closing
        bridge._web_cleanup = lambda: (server.close(), restore())
        return window, bridge
    except Exception:
        server.close()
        restore()
        raise


def run(*, demo=False, _test=None):
    import webview
    window, bridge = create_window(demo=demo)
    try:
        webview.start(_test, (window, bridge) if _test else None, gui="gtk",
                      http_server=False, debug=False, private_mode=True)
    finally:
        bridge._media.close()
        bridge._web_cleanup()
    return 0
