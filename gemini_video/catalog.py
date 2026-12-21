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


def filter_models(items, credential=None):
    """Consume the SDK pager, including subsequent pages, before publishing."""
    found = set()
    for index, item in enumerate(items):
        if index >= 2000:
            raise CatalogError("catalog_unavailable")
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
        client = make_sdk_client(credential)
        pager = client.models.list(config={"query_base": True, "page_size": 100,
            "http_options": {"timeout": 60_000, "retry_options": {"attempts": 1}}})
        return filter_models(pager, credential)
    except Exception:
        raise CatalogError("catalog_unavailable") from None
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
