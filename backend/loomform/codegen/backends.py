"""Code backends. They make a spec from a prompt and/or a picture, then write the code in passes."""
import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx

from ..backends.base import BackendStatus, Estimate, Provenance
from . import analysis, templates


@dataclass
class CodeInput:
    prompt: str | None
    image_png: bytes | None


class CodeBackend(ABC):
    id: str
    version: str
    components: list[str]

    @abstractmethod
    def check(self) -> BackendStatus: ...
    @abstractmethod
    def estimate(self) -> Estimate: ...
    @abstractmethod
    def provenance(self) -> Provenance: ...
    @abstractmethod
    def make_spec(self, inp: CodeInput) -> dict: ...
    @abstractmethod
    def write_pass(self, spec: dict, name: str, so_far: dict[str, list[str]], feedback: list[str] | None = None) -> list[str]:
        """feedback: what the checker disliked about the previous try, if there was one."""


class TemplateCodeBackend(CodeBackend):
    """Rules, not a model: a few object templates and outline-spun shapes. Runs anywhere."""
    id = "template"
    version = "1"
    components = ["loomform-finishing", "py-numpy", "py-pillow"]

    def check(self) -> BackendStatus:
        return BackendStatus(True, "template generator, no model")

    def estimate(self) -> Estimate:
        return Estimate(0.0, 0.0)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components),
                          {"method": "rule-based templates", "categories": list(templates.CATEGORIES), "simulated": False})

    def make_spec(self, inp: CodeInput) -> dict:
        feats = analysis.analyse(inp.image_png) if inp.image_png else None
        spec = templates.make_spec(inp.prompt, feats)
        if feats:
            spec["image_features"] = {k: feats[k] for k in ("aspect_h_over_w", "mirror_symmetry", "straight_edges", "palette")}
        return spec

    def write_pass(self, spec: dict, name: str, so_far: dict[str, list[str]], feedback: list[str] | None = None) -> list[str]:
        return templates.PASSES[name](spec)


class LlmCodeBackend(CodeBackend):
    """Asks a language model (any OpenAI-compatible chat endpoint) for the spec and each pass.
    OFF by default. It is NOT in licenses.yaml, so the licence gate blocks it until the owner has
    read the provider's terms and added an entry for "llm-code-provider". Never tested against a
    real provider; tested against a mock server only."""
    id = "llm"
    version = "1"
    components = ["llm-code-provider"]

    def __init__(self, url: str, key: str, model: str, client: httpx.Client | None = None, cost_per_job_usd: float = 0.05):
        if not (url and key and model):
            raise RuntimeError("The llm code backend needs LOOMFORM_LLM_URL, LOOMFORM_LLM_KEY and LOOMFORM_LLM_MODEL.")
        self.url, self.key, self.model, self.cost = url, key, model, cost_per_job_usd
        self.client = client or httpx.Client(timeout=httpx.Timeout(90, connect=10))

    def check(self) -> BackendStatus:
        return BackendStatus(True, "configured (not contacted)")

    def estimate(self) -> Estimate:
        return Estimate(0.0, self.cost)

    def provenance(self) -> Provenance:
        return Provenance(self.id, self.version, list(self.components), {"model": self.model})

    def _chat(self, system: str, user: str) -> str:
        r = self.client.post(self.url, headers={"Authorization": f"Bearer {self.key}"}, json={
            "model": self.model, "temperature": 0.2, "max_tokens": 2500,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]

    @staticmethod
    def _strip(text: str) -> str:
        m = re.search(r"```(?:json|javascript|js)?\n(.*?)```", text, re.S)
        return (m.group(1) if m else text).strip()

    def make_spec(self, inp: CodeInput) -> dict:
        feats = analysis.analyse(inp.image_png) if inp.image_png else None
        text = self._chat("You write short JSON specs for simple 3D objects. Reply with JSON only.",
                          json.dumps({"prompt": inp.prompt, "image_features": feats, "schema": "name, size{width,height,depth}, palette{primary,secondary,accent}, parts[]"}))
        try:
            spec = json.loads(self._strip(text))
        except json.JSONDecodeError as e:
            raise ValueError("the language model did not return valid JSON") from e
        if not isinstance(spec, dict) or "name" not in spec:
            raise ValueError("the spec has no name")
        spec.setdefault("category", "custom")
        spec["name"] = str(spec["name"])[:60]
        return spec

    def write_pass(self, spec: dict, name: str, so_far: dict[str, list[str]], feedback: list[str] | None = None) -> list[str]:
        text = self._chat(
            "You write the body lines of a Three.js function. Use only `new THREE.<Class>`, `root`, `primary`, `secondary`, `accent`, "
            "for (let i = 0; i < N; i++) loops with N <= 64, and no functions. Reply with code lines only.",
            json.dumps({"pass": name, "spec": spec, "previous": {k: v for k, v in so_far.items()}, "fix_these": feedback or []}))
        return self._strip(text).splitlines()
