"""GTK WebKit desktop shell. Assets are embedded in memory, with no HTTP server."""
from pathlib import Path
import base64
import hashlib

from .web_bridge import Bridge


def html_document():
    assets = Path(__file__).parent / "web"
    template = (assets / "index.html").read_text(encoding="utf-8")
    style = (assets / "style.css").read_text(encoding="utf-8")
    script = (assets / "app.js").read_text(encoding="utf-8")
    # These are trusted, checked-in assets. Model output never enters this template.
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    # pywebview uses eval for its native DOM bridge. Only our script is allowed inline.
    return template.replace("/*SCRIPT_HASH*/", digest).replace("/*STYLE*/", style).replace("/*SCRIPT*/", script)


def create_window(*, demo=False, bridge=None):
    import webview
    from webview.dom import DOMEventHandler

    bridge = bridge or Bridge(demo=demo)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    window = webview.create_window("Gemini Video Playground", html=html_document(),
                                   js_api=bridge, width=1180, height=800, min_size=(380, 420))
    bridge._attach(window)

    def loaded():
        element = window.dom.get_element("#drop")
        if element:
            element.on("dragover", DOMEventHandler(lambda event: None, prevent_default=True))
            element.on("drop", DOMEventHandler(bridge._drop, prevent_default=True))

    def closing():
        with bridge._lock:
            if bridge._session.busy or bridge._dialog or bridge._media.state()["busy"]:
                return False
            bridge._media.close()
            return True

    window.events.loaded += loaded
    window.events.closing += closing
    return window, bridge


def run(*, demo=False, _test=None):
    import webview
    window, bridge = create_window(demo=demo)
    webview.start(_test, (window, bridge) if _test else None, gui="gtk",
                  http_server=False, debug=False, private_mode=True)
    return 0
