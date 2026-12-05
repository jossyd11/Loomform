from dataclasses import dataclass

from .backends.base import Backend
from .backends.registry import build_backends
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


def build_context(settings: Settings, storage: Storage | None = None, backends: dict[str, Backend] | None = None) -> AppContext:
    db = Database(settings)
    db.create_all()
    register = Register.load(settings.licenses_file)
    problems = register.lint()
    if problems:
        raise RuntimeError("licenses.yaml problems: " + "; ".join(problems))
    if settings.env == "prod" and not settings.cookie_secure:
        raise RuntimeError("LOOMFORM_COOKIE_SECURE must be true when LOOMFORM_ENV=prod")
    return AppContext(
        settings=settings,
        db=db,
        storage=storage or make_storage(settings),
        backends=backends if backends is not None else build_backends(settings),
        register=register,
        throttle=LoginThrottle(settings.login_max_failures, settings.login_window_seconds),
    )
