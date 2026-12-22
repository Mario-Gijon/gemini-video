"""Project-scoped model discovery. Only explicit calls construct an SDK client."""
from dataclasses import dataclass

from .metrics import field
from .options import MODEL, MODEL_ID, capabilities
from .worker import make_sdk_client

# Exact IDs documented for other output types or APIs in the Models guide.
# The list API does not provide modality information.
INCOMPATIBLE = frozenset({
    "gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "gemini-3.1-flash-tts-preview",
    "gemini-3.8-live", "gemini-3.8-live-extended-thinking", "gemini-live-1",
    "gemini-3.1-flash-live-preview", "gemini-3.5-live-translate-preview",
    "gemini-2.5-flash-preview-tts", "gemini-2.5-pro-preview-tts",
    "gemini-2.5-flash-native-audio-preview-12-2025", "gemini-2.5-flash-image",
    "gemini-3.5-transcribe", "gemini-3.5-transcribe-live", "gemini-embedding-001",
    "gemini-3.1-flash-image", "gemini-3.1-flash-lite-image", "gemini-3-pro-image",
    "gemini-nano-banana-3", "gemini-nano-banana-2.1",
})


class CatalogError(Exception):
    """The catalog could not be loaded. Never includes SDK error text."""

    def __init__(self, code="catalog_unavailable"):
        self.code = code if code in CATALOG_MESSAGES else "catalog_unavailable"
        super().__init__(self.code)


CATALOG_MESSAGES = {
    "catalog_unavailable": "No se pudo actualizar el catálogo. Revisa el acceso del proyecto y vuelve a pulsar Actualizar modelos.",
    "credential_store": "No se pudo cargar la clave guardada. Revisa los permisos y la clave en Ajustes de acceso antes de actualizar.",
    "client_configuration": "No se pudo iniciar el cliente de modelos. Revisa la instalación de la aplicación antes de actualizar.",
    "invalid_key": "El servicio rechazó la clave. Revisa o reemplaza la clave en Ajustes de acceso y actualiza de nuevo.",
    "authentication": "El servicio requiere una credencial válida. Revisa la clave del proyecto y actualiza de nuevo.",
    "permission": "El servicio denegó el acceso. Revisa los permisos y las restricciones de la clave del proyecto.",
    "bad_request": "El servicio rechazó la solicitud de catálogo. Revisa la clave y la configuración del proyecto.",
    "not_found": "El servicio no encontró el recurso de catálogo. Revisa la configuración y el acceso del proyecto.",
    "rate_limit": "El servicio limitó las solicitudes. Espera un momento antes de actualizar de nuevo.",
    "service": "El servicio de modelos no está disponible. Inténtalo de nuevo más tarde.",
    "timeout": "La consulta agotó el tiempo de espera. Revisa la conexión y vuelve a actualizar.",
    "transport": "No se pudo conectar al servicio de modelos. Revisa la red y el DNS antes de actualizar.",
    "response": "La respuesta del catálogo no es válida o está incompleta. Vuelve a actualizar y comunica el código si persiste.",
    "bridge": "La aplicación no pudo completar la actualización del catálogo. Vuelve a actualizar y comunica el código si persiste.",
}


def catalog_message(code):
    code = code if code in CATALOG_MESSAGES else "catalog_unavailable"
    return f"{CATALOG_MESSAGES[code]} [{code}]"


def _sdk_error_code(exc):
    from google.genai import errors
    import httpx2
    from pydantic import ValidationError
    import json

    if isinstance(exc, errors.APIError):
        if exc.code == 400:
            details = exc.details
            if isinstance(details, dict):
                error = details.get("error", details)
                entries = error.get("details", []) if isinstance(error, dict) else []
                if isinstance(entries, list) and any(
                    isinstance(item, dict) and item.get("reason") in
                    ("API_KEY_INVALID", "API_KEY_EXPIRED") for item in entries
                ):
                    return "invalid_key"
        return {400: "bad_request", 401: "authentication", 403: "permission",
                404: "not_found", 429: "rate_limit"}.get(
                    exc.code, "service" if isinstance(exc.code, int) and 500 <= exc.code <= 599
                    else "catalog_unavailable")
    if isinstance(exc, (httpx2.TimeoutException, TimeoutError)):
        return "timeout"
    if isinstance(exc, (httpx2.TransportError, OSError)):
        return "transport"
    if isinstance(exc, (ValidationError, json.JSONDecodeError, UnicodeError, IndexError)):
        return "response"
    return "catalog_unavailable"


def _pager_items(pager):
    """Follow SDK pages even when an intermediate page has no models."""
    if not hasattr(pager, "next_page"):
        yield from pager
        return
    tokens = set()
    for _ in range(2001):
        if not isinstance(pager.page, list):
            raise CatalogError("response")
        for item in pager.page:
            if not isinstance(field(item, "name"), str):
                raise CatalogError("response")
            yield item
        token = pager.config.get("page_token")
        if not token:
            return
        if not isinstance(token, str) or token in tokens:
            raise CatalogError("response")
        tokens.add(token)
        pager.next_page()
    raise CatalogError("response")


def filter_models(items, credential=None):
    """Consume the SDK pager, including subsequent pages, before publishing."""
    found = set()
    for index, item in enumerate(items):
        if index >= 2000:
            raise CatalogError("response")
        name, actions = field(item, "name"), field(item, "supported_actions")
        if (not isinstance(name, str) or not name.startswith("models/")
                or not isinstance(actions, (list, tuple)) or "generateContent" not in actions):
            continue
        model = name[7:]
        if (not MODEL_ID.fullmatch(model) or model in INCOMPATIBLE
                or credential is not None and credential.redact(model) != model):
            continue
        found.add(model)
    return tuple(sorted(found))


def list_models(credential):
    """Read base model metadata using exactly the selected project's credential."""
    client = None
    try:
        try:
            client = make_sdk_client(credential)
        except Exception:
            raise CatalogError("client_configuration") from None
        try:
            pager = client.models.list(config={"query_base": True, "page_size": 100,
                "http_options": {"timeout": 60_000, "retry_options": {"attempts": 1}}})
            return filter_models(_pager_items(pager), credential)
        except CatalogError:
            raise
        except Exception as exc:
            raise CatalogError(_sdk_error_code(exc)) from None
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


@dataclass
class Entry:
    models: tuple[str, ...] | None = None
    selected: str | None = MODEL
    explicit: bool = False

    def update(self, models):
        self.models = tuple(models)
        if self.explicit and self.selected in self.models:
            return
        self.explicit = False
        self.selected = (MODEL if MODEL in self.models else
                         min(self.models, key=lambda m: (not capabilities(m)["video"], m), default=None))

    def available(self):
        return self.models if self.models is not None else (MODEL,)

    def select(self, model):
        if model not in self.available():
            return False
        self.selected, self.explicit = model, True
        return True

    def public(self):
        return {"models": [capabilities(m) for m in self.available()], "selected": self.selected,
                "loaded": self.models is not None}
