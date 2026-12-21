"""GTK 4 desktop interface. No credential or SDK access at import time."""
from pathlib import Path
import os

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

from .credentials import Credential, CredentialError, CredentialStore
from .export import ExportError, save_result
from .metrics import TARIFF
from .options import Options, capabilities, effective_options
from .session import Session, demo_run, live_run

ERRORS = {
    "client_configuration": "No se pudo cargar la configuración de acceso.",
    "access_rejected": "Gemini rechazó el acceso. Revisa la clave y los permisos del proyecto.",
    "invalid_options": "Las opciones seleccionadas no son válidas.",
    "invalid_input": "Selecciona un vídeo local y escribe una instrucción.",
    "upload_failed": "No se pudo subir el vídeo.",
    "invalid_upload": "La subida devolvió una respuesta inesperada.",
    "processing_failed": "No se pudo consultar el procesamiento.",
    "file_processing_failed": "El servicio no pudo procesar el vídeo.",
    "processing_timeout": "Se agotó el tiempo de procesamiento.",
    "invalid_active_file": "El archivo procesado no es válido.",
    "generation_failed": "No se pudo generar la respuesta.",
}
REASONS = {
    "No matching tariff for the effective model and tier.": "No hay tarifa para el modelo y nivel efectivos.",
    "Output and thinking counts are both required for the combined output estimate.": "Faltan los tokens de salida o de pensamiento.",
    "Agentic or automatic input, tool and cache partitions cannot be reconciled safely.": "No se puede separar con seguridad la entrada, las herramientas y la caché en este modo.",
    "Unknown processing mode.": "Modo de procesamiento desconocido.",
    "A complete input/cache partition with zero tool tokens is unavailable.": "Faltan datos suficientes para separar entrada y caché sin herramientas.",
    "Cached tokens exceed the reported prompt partition.": "La caché supera la entrada declarada.",
    "Reported total is smaller than output and thinking.": "El total declarado es inferior a la salida y el pensamiento.",
    "Reported total does not match the known token partition.": "El total declarado no coincide con los componentes conocidos.",
}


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
        self.store = store if store is not None else (None if demo else CredentialStore())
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

    def refresh_key(self):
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
        if self.session.start(self.path, self.prompt_text(), opts):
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

    @staticmethod
    def format_metrics(result):
        usage = result.usage
        def number(key):
            value = usage.get(key)
            return str(value) if value is not None else "Sin dato"
        lines = [f"Total · {number('total_token_count')}",
                 f"Entrada · {number('prompt_token_count')}",
                 f"Caché · {number('cached_content_token_count')}",
                 f"Herramientas · {number('tool_use_prompt_token_count')}",
                 f"Pensamiento · {number('thoughts_token_count')}",
                 f"Salida · {number('candidates_token_count')}",
                 f"Tiempo total · {result.total_seconds:.2f} s",
                 f"Subida · {result.upload_seconds:.2f} s",
                 f"Procesamiento · {result.processing_seconds:.2f} s",
                 f"Generación · {result.generation_seconds:.2f} s"]
        estimate = result.estimate.as_dict()
        status = {"complete": "completa", "partial": "parcial", "unavailable": "no disponible"}[estimate["status"]]
        lines.append("Estimación " + status + (f" · {estimate['estimated_usd']} USD" if estimate["estimated_usd"] is not None else ""))
        lines.extend(REASONS.get(r, "Datos insuficientes para la estimación.") for r in estimate["reasons"])
        lines.extend(["Cargo real sin verificar.", f"Tarifa Standard · {TARIFF['snapshot_date']}", TARIFF["source"]])
        return "\n".join(lines)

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
