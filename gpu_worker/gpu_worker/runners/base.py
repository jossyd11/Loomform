from dataclasses import dataclass
from typing import Callable, Protocol

from loomform.gpu_protocol import WorkerMeta, WorkRequest


class Cancelled(Exception):
    pass


@dataclass
class RunnerOutput:
    glb: bytes
    cutout_png: bytes
    meta: WorkerMeta


class Runner(Protocol):
    name: str

    def health(self) -> dict: ...

    def run(self, image_png: bytes, req: WorkRequest, progress: Callable[[str, float], None],
            check_cancel: Callable[[], None]) -> RunnerOutput:
        """Do the work. Call check_cancel() between steps; it raises Cancelled."""
