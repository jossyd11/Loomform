"""The Backend interface. Every model or service that makes an asset implements it,
so models can be swapped without touching the API, queue or UI."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable


class JobCancelled(Exception):
    """Raised by ctx.checkpoint() when the user cancelled or the GPU stop switch is on."""


@dataclass
class JobRequest:
    job_id: str
    input_type: str  # image | text
    prompt: str | None
    image_png: bytes | None
    seed: int
    params: dict
    extras: dict = field(default_factory=dict)  # data to embed in the output (passport id, components)


@dataclass
class RunContext:
    report: Callable[[str, float], None]  # (stage label, progress 0..1)
    checkpoint: Callable[[], None]  # call between steps; raises JobCancelled
    # Small notes that survive a crash or a stop. A backend that started remote work stores
    # the remote id here, so a resumed job reconnects instead of paying for a second run.
    remember: Callable[[str, object], None] = lambda key, value: None
    recall: Callable[[str], object] = lambda key: None


@dataclass
class BackendStatus:
    ok: bool
    detail: str = ""


@dataclass
class Estimate:
    gpu_seconds: float
    usd: float = 0.0


@dataclass
class RunResult:
    glb: bytes
    gpu_seconds_used: float
    notes: dict = field(default_factory=dict)  # goes into the licence passport under "runtime"
    extra_assets: dict[str, tuple[bytes, str]] = field(default_factory=dict)  # kind -> (bytes, content type)


@dataclass
class Provenance:
    backend_id: str
    backend_version: str
    components: list[str]  # ids in licenses.yaml
    settings: dict


class Backend(ABC):
    id: str
    version: str
    components: list[str]

    @abstractmethod
    def check(self) -> BackendStatus:
        """Is the backend reachable and configured? Must be cheap and must not use the GPU."""

    @abstractmethod
    def estimate(self, req: JobRequest) -> Estimate:
        """Expected GPU seconds and cost. Used to reserve the user's budget before running."""

    @abstractmethod
    def run(self, req: JobRequest, ctx: RunContext) -> RunResult:
        """Do the work. Must call ctx.checkpoint() between steps so cancel and stop work."""

    @abstractmethod
    def provenance(self) -> Provenance:
        """Which components (models, libraries) are involved. Checked against licenses.yaml."""
