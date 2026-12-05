from ..config import Settings
from .base import Backend
from .fake import FakeBackend


def build_backends(settings: Settings) -> dict[str, Backend]:
    """Only backends named in LOOMFORM_ENABLED_BACKENDS are created.
    Future backends (pixal3d, trellis2, ...) register here, one line each."""
    factories = {"fake": lambda: FakeBackend()}
    out: dict[str, Backend] = {}
    for bid in settings.backend_ids:
        if bid not in factories:
            raise RuntimeError(f"unknown backend {bid!r}; known: {sorted(factories)}")
        out[bid] = factories[bid]()
    if settings.default_backend not in out:
        raise RuntimeError("LOOMFORM_DEFAULT_BACKEND must be one of the enabled backends")
    return out
