from dataclasses import dataclass

from .backends.base import Backend
from .backends.base import ConceptBackend, DepthBackend
from .backends.registry import build_backends, build_code_backends, build_concept_backends, build_depth_backends
from .config import Settings
from .db import Database
from .licensing import Register
from .security import LoginThrottle
from .storage import Storage, make_storage


@dataclass
class AppContext:
    settings: Settings
    db: Database
    storage: Storage
    backends: dict[str, Backend]
    register: Register
    throttle: LoginThrottle
    concept_backends: dict[str, ConceptBackend]
    depth_backends: dict[str, DepthBackend]
    code_backends: dict


def build_context(settings: Settings, storage: Storage | None = None, backends: dict[str, Backend] | None = None) -> AppContext:
    if settings.env == "prod" and not settings.cookie_secure:
        raise RuntimeError("LOOMFORM_COOKIE_SECURE must be true when LOOMFORM_ENV=prod")
    db = Database(settings)
    if settings.env == "prod":
        # Production never changes the schema by itself: run `python -m loomform.cli migrate` first.
        if not db.is_up_to_date():
            raise RuntimeError("Database schema is not up to date. Run: python -m loomform.cli migrate")
    else:
        db.migrate()  # dev and tests use the same migrations as production
    register = Register.load(settings.licenses_file)
    problems = register.lint()
    if problems:
        raise RuntimeError("licenses.yaml problems: " + "; ".join(problems))
    return AppContext(
        settings=settings,
        db=db,
        storage=storage or make_storage(settings),
        backends=backends if backends is not None else build_backends(settings),
        register=register,
        throttle=LoginThrottle(settings.login_max_failures, settings.login_window_seconds),
        concept_backends=build_concept_backends(settings),
        depth_backends=build_depth_backends(settings),
        code_backends=build_code_backends(settings),
    )
