"""GTK 4 desktop interface. No credential or SDK access at import time."""
from pathlib import Path
import os

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from .credentials import Credential, CredentialError, CredentialStore
from .profiles import ProfileStore
from .export import ExportError, save_result
from .options import Options, capabilities, effective_options
from .session import Session, demo_run, live_run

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
        self.store = store if store is not None else (None if demo else ProfileStore())
        self.path = None
        self.result = None
        self.configured = False
        self._width = 0
        self._settings = None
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
        self.file_label = label("Ningún vídeo seleccionado", wrap=True)
        self.file_label.set_hexpand(True)
        choose = Gtk.Button(label="Elegir vídeo…")
        choose.connect("clicked", self.choose_video)
        row.append(choose)
        row.append(self.file_label)
        root.append(row)
        if not demo:
            root.append(label("Proyecto (administra perfiles en la interfaz WebView)"))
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
        for i, (name, control) in enumerate((("Modelo", self.model), ("Modo", self.mode),
                                             ("Pensamiento", self.thinking), ("Resolución", self.resolution),
                                             ("FPS opcionales", self.fps))):
            grid.attach(label(name), i % 3, (i // 3) * 2, 1, 1)
            grid.attach(control, i % 3, (i // 3) * 2 + 1, 1, 1)
            control.set_hexpand(True)
        root.append(grid)
        self.mode.connect("notify::selected", self.mode_changed)
        self.mode_changed()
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

    def options(self):
        raw = self.fps.get_text().strip() if self.fps.get_sensitive() else ""
        opts = Options(model=selected(self.model), mode=selected(self.mode),
                       thinking=selected(self.thinking), resolution=selected(self.resolution),
                       fps=float(raw) if raw else None)
        effective_options(opts)
        return opts

    def project_changed(self, *args):
        if self.demo or not hasattr(self, '_profile_ids'):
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

    def refresh_key(self):
        if not self.demo:
            try:
                data = self.store.list()
                self._profile_ids = [None] + [p['id'] for p in data['profiles']]
                self._profile_names = {p['id']: p['name'] for p in data['profiles']}
                self.project.handler_block_by_func(self.project_changed)
                self.project.set_model(Gtk.StringList.new(["Selecciona un proyecto"] + [p['name'] for p in data['profiles']]))
                self.project.set_selected(self._profile_ids.index(data['selected']))
                self.project.handler_unblock_by_func(self.project_changed)
                self.configured = data['selected'] is not None
                self.key_status.set_text("Proyecto seleccionado." if self.configured else "Selecciona un proyecto.")
            except (CredentialError, OSError):
                self.configured = False
                self.key_status.set_text("La configuración de proyectos no está disponible.")
            return
        if self.demo and self.store is None:
            self.configured = False
            self.key_status.set_text("Acceso simulado · No se requiere clave.")
            return
        try:
            self.configured = self.store.is_configured()
            message = ("Clave configurada · Sin validación en línea." if self.configured
                       else "Falta la clave. Configúrala en Ajustes de acceso.")
        except CredentialError:
            self.configured = False
            message = "La configuración de acceso no es segura o no está disponible."
        self.key_status.set_text(message)
        if self.configured:
            self.key_status.remove_css_class("warning")
        else:
            self.key_status.add_css_class("warning")

    def refresh_actions(self):
        self.analyze.set_sensitive(not self.session.busy and (self.demo or self.configured)
                                   and self.path is not None and bool(self.prompt_text().strip()))
        self.copy.set_sensitive(self.result is not None)
        self.save.set_sensitive(self.result is not None)

    def prompt_text(self):
        buf = self.prompt.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)

    def select_path(self, path):
        self.path = Path(path) if path and Path(path).is_file() else None
        self.file_label.set_text(self.path.name if self.path else "Ningún vídeo seleccionado")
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
        if not self.demo:
            self.status.set_text("Administra los perfiles en la interfaz WebView principal.")
            return
        if self.demo and self.store is None:
            self.status.set_text("La simulación no utiliza credenciales.")
            return
        if self._settings is not None:
            self._settings.present()
            return
        dialog = Gtk.Window(title="Ajustes de acceso", transient_for=self, modal=True)
        self._settings = dialog
        dialog.set_default_size(380, -1)
        content = box()
        margins(content, 18)
        dialog.set_child(content)
        content.append(label("Nueva clave de API", wrap=True))
        entry = Gtk.Entry(visibility=False, activates_default=True)
        entry.set_input_purpose(Gtk.InputPurpose.PASSWORD)
        content.append(entry)
        message = label("Se guardará de forma privada en este equipo.", wrap=True)
        content.append(message)
        save = Gtk.Button(label="Guardar clave")
        save.add_css_class("suggested-action")
        content.append(save)
        dialog.set_default_widget(save)
        def close(*unused):
            entry.set_text("")
            self._settings = None
            return False
        dialog.connect("close-request", close)
        def submit(*unused):
            try:
                self.store.save(Credential(entry.get_text().strip()))
            except CredentialError:
                message.set_text("No se pudo guardar. Revisa el formato y los permisos.")
                entry.set_text("")
                return
            except OSError:
                message.set_text("No se pudo guardar la clave.")
                entry.set_text("")
                return
            entry.set_text("")
            self.refresh_key()
            self.refresh_actions()
            dialog.close()
        save.connect("clicked", submit)
        dialog.present()
        return dialog, entry, save

    def analyze_clicked(self, *args):
        if self.session.busy or not (self.demo or self.configured) or not self.path or not self.prompt_text().strip():
            return
        try:
            opts = self.options()
        except (ValueError, TypeError):
            self.status.set_text("FPS no válidos. Introduce un número mayor que 0 y hasta 24.")
            return
        dispatch = None
        project_label = None
        if not self.demo:
            ident = self._profile_ids[self.project.get_selected()]
            try:
                credential = self.store.load_profile(ident)
                project_label = self._profile_names[ident]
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
