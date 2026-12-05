from ..config import Settings
from .base import Backend, ConceptBackend, DepthBackend
from .fake import FakeBackend, FakeImageOnlyBackend
from .fake_extra import FakeConceptBackend, HeuristicDepthBackend


def _build(kind: str, ids: list[str], default: str, factories: dict) -> dict:
    out = {}
    for bid in ids:
        if bid not in factories:
            raise RuntimeError(f"unknown {kind} backend {bid!r}; known: {sorted(factories)}")
        out[bid] = factories[bid]()
    if default not in out:
        raise RuntimeError(f"the default {kind} backend must be one of the enabled ones")
    return out


def build_backends(settings: Settings) -> dict[str, Backend]:
    """Only backends named in LOOMFORM_ENABLED_BACKENDS are created.
    Future backends register here, one line each."""
    def remote():
        from .remote import RemoteMeshBackend  # imported lazily: it needs httpx and worker settings
        return RemoteMeshBackend(settings)

    return _build("mesh", settings.backend_ids, settings.default_backend,
                  {"fake": lambda: FakeBackend(), "fake-img": lambda: FakeImageOnlyBackend(), "trellis2": remote})


def build_concept_backends(settings: Settings) -> dict[str, ConceptBackend]:
    def remote():
        from .remote import RemoteConceptBackend
        return RemoteConceptBackend(settings)

    return _build("concept", settings.concept_backend_ids, settings.default_concept_backend,
                  {"fake": lambda: FakeConceptBackend(), "qwen-image": remote})


def build_code_backends(settings: Settings) -> dict:
    from ..codegen.backends import LlmCodeBackend, TemplateCodeBackend

    return _build("code", settings.code_backend_ids, settings.default_code_backend,
                  {"template": lambda: TemplateCodeBackend(),
                   "llm": lambda: LlmCodeBackend(settings.llm_url, settings.llm_key, settings.llm_model)})


def build_depth_backends(settings: Settings) -> dict[str, DepthBackend]:
    def remote():
        from .remote import RemoteDepthBackend
        return RemoteDepthBackend(settings)

    return _build("depth", settings.depth_backend_ids, settings.default_depth_backend,
                  {"heuristic": lambda: HeuristicDepthBackend(), "depth-anything-v2-small": remote})
