from dataclasses import dataclass
from typing import Protocol
from collections.abc import Callable

from loomform.gpu_protocol import WorkerMeta, WorkRequest


class Cancelled(Exception):
    pass


@dataclass
class RunnerOutput:
    files: dict[str, bytes]  # file name (see loomform.gpu_protocol.TASK_FILES) -> bytes
    meta: WorkerMeta


class Runner(Protocol):
    name: str
    tasks: tuple[str, ...]

    def health(self) -> dict: ...

    def run(self, req: WorkRequest, image_png: bytes | None, progress: Callable[[str, float], None],
            check_cancel: Callable[[], None]) -> RunnerOutput:
        """Do the work for req.task. Call check_cancel() between steps; it raises Cancelled."""
