"""Application lifecycle and self-terminating GTK smoke test."""
from dataclasses import replace
from pathlib import Path
import tempfile

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from .ui import Playground


class Smoke:
    def __init__(self, app, window):
        self.app = app
        self.window = window
        self.directory = tempfile.TemporaryDirectory()
        self.success = False
        self.steps = 0
        self.phase = 'text'

    def fail(self):
        print("GTK offline smoke: FAIL", flush=True)
        self.app.quit()
        return GLib.SOURCE_REMOVE

    def begin(self):
        try:
            w = self.window
            assert w.demo and w.configured and not w.analyze.get_sensitive()
            assert all(not c.get_visible() for c in w.media_controls)
            w.prompt.get_buffer().set_text("Instrucción de texto.")
            assert w.analyze.get_sensitive()
            w.analyze.emit("clicked")
            assert w.session.busy and not w.analyze.get_sensitive()
            assert not w.session.start(None, "duplicate", w.options())
            GLib.timeout_add(50, self.poll)
        except Exception:
            return self.fail()
        return GLib.SOURCE_REMOVE

    def start_video(self):
        w = self.window
        w.mode.set_selected(1)
        w.fps.set_text("2")
        path = Path(self.directory.name) / "sample.mp4"
        path.write_bytes(b"offline fixture")
        w.select_path(path)
        assert all(c.get_visible() for c in w.media_controls) and w.options().fps == 2
        w.select_path(None)
        assert all(not c.get_visible() for c in w.media_controls)
        w.select_path(path)
        assert w.options().fps == 2
        w.mode.set_selected(0)
        assert not w.fps.get_sensitive() and w.fps.get_text() == ""
        assert w.options().fps is None
        w.prompt.get_buffer().set_text("Describe la escena.")
        assert w.analyze.get_sensitive()
        w.analyze.emit("clicked")
        assert w.session.busy and not w.analyze.get_sensitive()
        assert not w.session.start(path, "duplicate", w.options())

    def poll(self):
        try:
            w = self.window
            self.steps += 1
            if w.session.busy:
                if self.steps > 100:
                    return self.fail()
                return GLib.SOURCE_CONTINUE
            if self.phase == 'text':
                assert w.result and w.result.input_type == 'text'
                assert w.result.upload_seconds is None and w.result.processing_seconds is None
                assert 'Estimación no disponible' in w.metric_text.get_text()
                self.phase = 'video'
                self.start_video()
                return GLib.SOURCE_CONTINUE
            assert w.result and "simulado" in w.result.text
            assert w.result.input_type == 'video'
            assert w.copy.get_sensitive() and w.save.get_sensitive()
            assert "Estimación" in w.metric_text.get_text()
            w.finished(replace(w.result, partial=True, finish_reason="MAX_TOKENS"), None)
            assert w.warning.get_visible() and "MAX_TOKENS" in w.warning.get_text()
            self.success = True
            print("GTK offline smoke: PASS (text, video, reset, FPS, single worker, result, partial)", flush=True)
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
        window = Playground(application, demo=demo)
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
