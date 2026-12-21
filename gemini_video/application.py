"""Application lifecycle and self-terminating GTK smoke test."""
from dataclasses import replace
from pathlib import Path
import tempfile

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from .ui import Playground


class MemoryStore:
    """Smoke-only store. Never opens a credential file."""
    def __init__(self):
        self.configured = False

    def is_configured(self):
        return self.configured

    def save(self, credential):
        self.configured = True


class Smoke:
    def __init__(self, app, window):
        self.app = app
        self.window = window
        self.directory = tempfile.TemporaryDirectory()
        self.success = False
        self.steps = 0

    def fail(self):
        print("GTK offline smoke: FAIL", flush=True)
        self.app.quit()
        return GLib.SOURCE_REMOVE

    def begin(self):
        try:
            w = self.window
            assert w.demo and not w.analyze.get_sensitive()
            dialog, entry, save = w.settings()
            assert not entry.get_visibility()
            entry.set_text("FAKE_SMOKE_KEY")
            save.emit("clicked")
            assert w.configured and entry.get_text() == ""
            w.mode.set_selected(1)
            w.fps.set_text("2")
            assert w.options().fps == 2
            w.mode.set_selected(0)
            assert not w.fps.get_sensitive() and w.fps.get_text() == ""
            assert w.options().fps is None
            path = Path(self.directory.name) / "sample.mp4"
            path.write_bytes(b"offline fixture")
            w.select_path(path)
            w.prompt.get_buffer().set_text("Describe la escena.")
            assert w.analyze.get_sensitive()
            w.analyze.emit("clicked")
            assert w.session.busy and not w.analyze.get_sensitive()
            assert not w.session.start(path, "duplicate", w.options())
            GLib.timeout_add(50, self.poll)
        except Exception:
            return self.fail()
        return GLib.SOURCE_REMOVE

    def poll(self):
        try:
            w = self.window
            self.steps += 1
            if w.session.busy:
                if self.steps > 100:
                    return self.fail()
                return GLib.SOURCE_CONTINUE
            assert w.result and "simulado" in w.result.text
            assert w.copy.get_sensitive() and w.save.get_sensitive()
            assert "Estimación" in w.metric_text.get_text()
            w.finished(replace(w.result, partial=True, finish_reason="MAX_TOKENS"), None)
            assert w.warning.get_visible() and "MAX_TOKENS" in w.warning.get_text()
            self.success = True
            print("GTK offline smoke: PASS (settings, FPS, single worker, result, partial)", flush=True)
            self.app.quit()
        except Exception:
            return self.fail()
        return GLib.SOURCE_REMOVE


def run(*, demo=False, smoke=False):
    app = Gtk.Application(application_id="org.geminivideo.Playground",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    state = {}
    def activate(application):
        if "window" in state:
            state["window"].present()
            return
        window = Playground(application, demo=demo, store=MemoryStore() if smoke else None)
        state["window"] = window
        window.present()
        if smoke:
            state["smoke"] = Smoke(application, window)
            GLib.timeout_add(200, state["smoke"].begin)
    app.connect("activate", activate)
    code = app.run([])
    if smoke:
        test = state.get("smoke")
        if test:
            test.directory.cleanup()
        return 0 if code == 0 and test and test.success else 1
    return code
