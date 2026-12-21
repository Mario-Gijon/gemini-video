"""GTK 4 desktop interface. No credential or SDK access at import time."""
from pathlib import Path
import os

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from .credentials import CredentialError
from .profiles import MemoryProfiles, ProfileStore
from .export import ExportError, save_result
from .options import Options, capabilities, effective_options
from .session import Session, demo_run, live_run
from .web_bridge import video_path

from .ui_text import ERRORS, format_metrics


def label(text, *, wrap=False):
    widget = Gtk.Label(label=text, xalign=0)
    widget.set_wrap(wrap)
    if wrap:
        widget.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    return widget


def box(vertical=True, spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                   spacing=spacing)


def margins(widget, n):
    for side in ("top", "bottom", "start", "end"):
        getattr(widget, "set_margin_" + side)(n)


def dropdown(values):
    return Gtk.DropDown.new_from_strings(values)


def selected(widget):
    return widget.get_selected_item().get_string()


def scroller(child):
    scroll = Gtk.ScrolledWindow()
    scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    scroll.set_child(child)
    return scroll


class Playground(Gtk.ApplicationWindow):
    def __init__(self, app, *, demo=False, store=None, dispatch=None):
        super().__init__(application=app, title="Gemini Video Playground")
        self.set_default_size(1060, 780)
        self.demo = demo
        self.store = store if store is not None else (MemoryProfiles() if demo else ProfileStore())
        if demo and store is None:
            self.store.add("Proyecto de demostración")
            self.store.select(self.store.list()['profiles'][0]['id'])
        self.path = None
        self.result = None
        self.configured = False
        self._width = 0
        self.session = Session(dispatch or (demo_run if demo else live_run), self.schedule,
                               self.progress, self.finished)
        header = Gtk.HeaderBar()
        self.set_titlebar(header)
        settings = Gtk.Button(label="Ajustes de acceso")
        settings.connect("clicked", self.settings)
        header.pack_end(settings)
        root = box(spacing=16)
        margins(root, 18)
        outer = scroller(root)
        self.set_child(outer)
        if demo:
            banner = label("SIMULACIÓN SIN CONEXIÓN · No se envían datos", wrap=True)
            banner.add_css_class("accent")
            root.append(banner)
        self.key_status = label("", wrap=True)
        root.append(self.key_status)
        row = box(False)
        self.file_label = label("Entrada de texto · Vídeo opcional", wrap=True)
        self.file_label.set_hexpand(True)
        self.choose = Gtk.Button(label="Elegir vídeo…")
        self.choose.connect("clicked", self.choose_video)
        self.remove = Gtk.Button(label="Retirar vídeo")
        self.remove.connect("clicked", lambda *args: self.select_path(None))
        row.append(self.choose)
        row.append(self.file_label)
        row.append(self.remove)
        root.append(row)
        root.append(label("Proyecto" if demo else "Proyecto (administra perfiles en WebView)"))
        self.project = dropdown(["Selecciona un proyecto"])
        self.project.connect("notify::selected", self.project_changed)
        root.append(self.project)
        grid = Gtk.Grid(column_spacing=12, row_spacing=6)
        caps = capabilities()
        self.model = dropdown([caps["model"]])
        self.mode = dropdown(list(caps["modes"]))
        self.thinking = dropdown(caps["thinking_levels"])
        self.thinking.set_selected(3)
        self.resolution = dropdown(caps["resolutions"])
        self.resolution.set_selected(2)
        self.fps = Gtk.Entry(placeholder_text="Sin especificar")
        self.fps.set_input_purpose(Gtk.InputPurpose.NUMBER)
        self.fps.set_width_chars(10)
        self.media_controls = []
        for i, (name, control) in enumerate((("Modelo", self.model), ("Modo", self.mode),
                                             ("Pensamiento", self.thinking), ("Resolución", self.resolution),
                                             ("FPS opcionales", self.fps))):
            caption = label(name)
            grid.attach(caption, i % 3, (i // 3) * 2, 1, 1)
            grid.attach(control, i % 3, (i // 3) * 2 + 1, 1, 1)
            control.set_hexpand(True)
            if control in (self.mode, self.resolution, self.fps):
                self.media_controls.extend((caption, control))
        root.append(grid)
        self.mode.connect("notify::selected", self.mode_changed)
        self.mode_changed()
        self.update_input_controls()
        root.append(label("Instrucción"))
        self.prompt = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.prompt.get_buffer().connect("changed", lambda *args: self.refresh_actions())
        self.prompt.set_top_margin(8)
        self.prompt.set_bottom_margin(8)
        self.prompt.set_left_margin(8)
        self.prompt.set_right_margin(8)
        prompt_scroll = scroller(self.prompt)
        prompt_scroll.set_min_content_height(90)
        prompt_scroll.add_css_class("frame")
        root.append(prompt_scroll)
        action = box(False)
        self.analyze = Gtk.Button(label="Analizar")
        self.analyze.add_css_class("suggested-action")
        self.analyze.connect("clicked", self.analyze_clicked)
        action.append(self.analyze)
        self.status = label("Listo", wrap=True)
        action.append(self.status)
        root.append(action)
        self.progressbar = Gtk.ProgressBar()
        self.progressbar.set_visible(False)
        root.append(self.progressbar)
        self.warning = label("", wrap=True)
        self.warning.add_css_class("warning")
        self.warning.set_visible(False)
        root.append(self.warning)
        self.panes = box(False, 16)
        self.result_box = box()
        self.result_box.set_hexpand(True)
        heading = label("Resultado")
        heading.add_css_class("heading")
        self.result_box.append(heading)
        self.output = Gtk.TextView(editable=False, cursor_visible=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        self.output.set_top_margin(10)
        self.output.set_left_margin(10)
        output_scroll = scroller(self.output)
        output_scroll.set_min_content_height(230)
        output_scroll.set_vexpand(True)
        output_scroll.add_css_class("frame")
        self.result_box.append(output_scroll)
        buttons = box(False)
        self.copy = Gtk.Button(label="Copiar")
        self.copy.connect("clicked", self.copy_result)
        self.save = Gtk.Button(label="Guardar como…")
        self.save.connect("clicked", self.save_dialog)
        buttons.append(self.copy)
        buttons.append(self.save)
        self.result_box.append(buttons)
        self.metrics = box(spacing=6)
        margins(self.metrics, 12)
        self.metrics.add_css_class("frame")
        self.metrics.set_size_request(230, -1)
        self.metric_text = label("Sin datos de uso.", wrap=True)
        heading = label("Uso y coste hipotético")
        heading.add_css_class("heading")
        self.metrics.append(heading)
        self.metrics.append(self.metric_text)
        self.metric_text.set_max_width_chars(34)
        self.panes.append(self.result_box)
        self.panes.append(self.metrics)
        root.append(self.panes)
        self.add_tick_callback(self.resize_panes)
        self.connect("close-request", self.close_requested)
        self.refresh_key()
        self.refresh_actions()

    @staticmethod
    def schedule(callback, *args):
        def invoke():
            callback(*args)
            return GLib.SOURCE_REMOVE
        GLib.idle_add(invoke)

    def resize_panes(self, widget, clock, *unused):
        width = self.get_width()
        if width != self._width:
            self._width = width
            self.panes.set_orientation(Gtk.Orientation.VERTICAL if width < 760 else Gtk.Orientation.HORIZONTAL)
        return GLib.SOURCE_CONTINUE

    def mode_changed(self, *args):
        enabled = selected(self.mode) != "AGENTIC"
        self.fps.set_sensitive(enabled)
        if not enabled:
            self.fps.set_text("")

    def update_input_controls(self):
        for control in self.media_controls:
            control.set_visible(self.path is not None)
        self.remove.set_visible(self.path is not None)

    def options(self):
        if self.path is None:
            opts = Options(model=selected(self.model), thinking=selected(self.thinking))
            effective_options(opts, "text")
            return opts
        raw = self.fps.get_text().strip() if self.fps.get_sensitive() else ""
        opts = Options(model=selected(self.model), mode=selected(self.mode),
                       thinking=selected(self.thinking), resolution=selected(self.resolution),
                       fps=float(raw) if raw else None)
        effective_options(opts)
        return opts

    def project_changed(self, *args):
        if not hasattr(self, '_profile_ids'):
            return
        index = self.project.get_selected()
        try:
            ident = self._profile_ids[index] if index < len(self._profile_ids) else None
            self.store.select(ident)
            self.configured = ident is not None
            self.key_status.set_text("Proyecto seleccionado." if self.configured else "Selecciona un proyecto.")
            self.refresh_actions()
        except (CredentialError, OSError):
            self.configured = False
            self.key_status.set_text("No se pudo seleccionar el proyecto.")
            self.refresh_actions()

    def refresh_key(self):
        try:
            data = self.store.list()
            self._profile_ids = [None] + [p['id'] for p in data['profiles']]
            self._profile_names = {p['id']: p['name'] for p in data['profiles']}
            self.project.handler_block_by_func(self.project_changed)
            try:
                self.project.set_model(Gtk.StringList.new(["Selecciona un proyecto"] + [p['name'] for p in data['profiles']]))
                self.project.set_selected(self._profile_ids.index(data['selected']))
            finally:
                self.project.handler_unblock_by_func(self.project_changed)
            self.configured = data['selected'] is not None
            message = "Proyecto seleccionado." if self.configured else "Selecciona un proyecto."
        except (CredentialError, OSError):
            self.configured = False
            message = "La configuración de proyectos no está disponible."
        self.key_status.set_text(message)
        if self.configured:
            self.key_status.remove_css_class("warning")
        else:
            self.key_status.add_css_class("warning")

    def refresh_actions(self):
        self.analyze.set_sensitive(not self.session.busy and self.configured and bool(self.prompt_text().strip()))
        self.choose.set_sensitive(not self.session.busy)
        self.remove.set_sensitive(not self.session.busy)
        for control in (self.project, self.model, self.mode, self.thinking, self.resolution, self.prompt):
            control.set_sensitive(not self.session.busy)
        self.fps.set_sensitive(not self.session.busy and selected(self.mode) != "AGENTIC")
        self.copy.set_sensitive(self.result is not None)
        self.save.set_sensitive(self.result is not None)

    def prompt_text(self):
        buf = self.prompt.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

    def select_path(self, path):
        if self.session.busy:
            return
        if path is not None:
            valid = video_path(str(path))
            if valid is None:
                self.status.set_text("Selecciona un vídeo local compatible.")
                return
            self.path = valid
        else:
            self.path = None
        self.update_input_controls()
        self.file_label.set_text("Entrada de vídeo · " + self.path.name if self.path else "Entrada de texto · Vídeo opcional")
        self.refresh_actions()

    def choose_video(self, *args):
        dialog = Gtk.FileDialog(title="Elegir vídeo", modal=True)
        filt = Gtk.FileFilter()
        filt.set_name("Vídeos")
        filt.add_mime_type("video/*")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(filt)
        dialog.set_filters(filters)
        def done(d, res):
            try:
                file = d.open_finish(res)
                self.select_path(file.get_path())
            except GLib.Error:
                pass
        dialog.open(self, None, done)

    def settings(self, *args):
        self.status.set_text("La simulación usa proyectos ficticios en memoria." if self.demo
                             else "Administra los perfiles en la interfaz WebView principal.")

    def analyze_clicked(self, *args):
        if self.session.busy or not self.configured or not self.prompt_text().strip():
            return
        try:
            opts = self.options()
        except (ValueError, TypeError):
            self.status.set_text("FPS no válidos. Introduce un número mayor que 0 y hasta 24.")
            return
        dispatch = None
        project_label = None
        ident = self._profile_ids[self.project.get_selected()]
        project_label = self._profile_names.get(ident)
        if not self.demo:
            try:
                credential = self.store.load_profile(ident)
                project_label = credential.redact(project_label)
            except (CredentialError, OSError, KeyError):
                self.status.set_text("No se pudo cargar la clave del proyecto seleccionado.")
                return
            dispatch = lambda path, prompt, options, progress: live_run(path, prompt, options, progress, credential=credential)
        if self.session.start(self.path, self.prompt_text(), opts, dispatch=dispatch, project_label=project_label):
            self.result = None
            self.output.get_buffer().set_text("")
            self.metric_text.set_text("Esperando datos de uso.")
            self.warning.set_visible(False)
            self.progressbar.set_visible(True)
            self.status.set_text("Iniciando…")
            self.refresh_actions()
            GLib.timeout_add(100, self.pulse)

    def pulse(self):
        if not self.session.busy:
            return GLib.SOURCE_REMOVE
        self.progressbar.pulse()
        return GLib.SOURCE_CONTINUE

    def progress(self, stage):
        self.status.set_text({"uploading": "Subiendo…", "processing": "Procesando…",
                              "generating": "Generando…"}[stage])
        self.progressbar.pulse()

    def finished(self, result, error):
        self.progressbar.set_visible(False)
        if error:
            code, cleanup = error
            self.status.set_text(ERRORS.get(code, "No se pudo completar el análisis.")
                                 + (" No se pudo eliminar el archivo remoto." if cleanup else ""))
            if code == "client_configuration" and not self.demo:
                self.configured = False
                self.key_status.set_text("No se pudo cargar la clave. Vuelve a configurarla en Ajustes de acceso.")
                self.key_status.add_css_class("warning")
            else:
                self.refresh_key()
        else:
            self.result = result
            self.output.get_buffer().set_text(result.text)
            self.status.set_text("Análisis finalizado.")
            messages = []
            if result.partial:
                messages.append("Respuesta parcial · Se alcanzó MAX_TOKENS. No se reintentará automáticamente.")
            if result.cleanup_failed:
                messages.append("No se pudo eliminar el archivo remoto.")
            self.warning.set_text("\n".join(messages))
            self.warning.set_visible(bool(messages))
            self.metric_text.set_text(self.format_metrics(result))
        self.refresh_actions()

    format_metrics = staticmethod(format_metrics)

    def copy_result(self, *args):
        if self.result:
            value = GObject.Value(GObject.TYPE_STRING, self.result.text)
            self.get_clipboard().set_content(Gdk.ContentProvider.new_for_value(value))

    def save_dialog(self, *args):
        if not self.result:
            return
        result = self.result
        dialog = Gtk.FileDialog(title="Guardar resultado", modal=True, initial_name="resultado.md")
        def done(d, res):
            try:
                file = d.save_finish(res)
            except GLib.Error:
                return
            path = file.get_path()
            if not path:
                self.status.set_text("Selecciona una carpeta local.")
                return
            path = Path(path)
            if path.suffix.lower() not in {".md", ".txt"}:
                path = Path(str(path) + ".md")
            else:
                path = path.with_suffix(path.suffix.lower())
            def publish(overwrite=False):
                try:
                    save_result(path.parent, path.stem, result, overwrite=overwrite, extension=path.suffix.lower()[1:])
                    self.status.set_text("Resultado y datos guardados.")
                except (ExportError, OSError, ValueError):
                    self.status.set_text("No se pudo guardar el resultado y sus datos.")
            if any(os.path.lexists(p) for p in (path, path.with_suffix(".json"))):
                alert = Gtk.AlertDialog(message="Ya existe un archivo de destino.",
                                        detail="¿Reemplazar el resultado y su archivo JSON?",
                                        buttons=["Cancelar", "Reemplazar"], cancel_button=0, default_button=0)
                def confirmed(a, response):
                    try:
                        if a.choose_finish(response) == 1:
                            publish(True)
                    except GLib.Error:
                        pass
                alert.choose(self, None, confirmed)
            else:
                publish()
        dialog.save(self, None, done)

    def close_requested(self, *args):
        if self.session.busy:
            self.status.set_text("Espera a que termine el análisis antes de cerrar.")
            return True
        return False
