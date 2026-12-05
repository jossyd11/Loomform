"""Global state kept in the database: the GPU stop switch."""
from sqlalchemy.orm import Session

from .config import Settings
from .models import SystemState

GPU_STOP = "gpu_stop"


def gpu_stopped(session: Session, settings: Settings) -> bool:
    """True if the environment flag OR the database flag says stop."""
    if settings.gpu_stop:
        return True
    row = session.get(SystemState, GPU_STOP)
    return bool(row and row.value == "1")


def set_gpu_stop(session: Session, stopped: bool, by: str | None) -> None:
    row = session.get(SystemState, GPU_STOP)
    if row is None:
        session.add(SystemState(key=GPU_STOP, value="1" if stopped else "0", updated_by=by))
    else:
        row.value = "1" if stopped else "0"
        row.updated_by = by
