"""Licence register + licence gate + licence passport."""
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from . import __version__

REQUIRED = ("code_license", "weights_license", "region_limits", "commercial_use", "status", "source")


class LicenceGateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Register:
    components: dict[str, dict]

    @classmethod
    def load(cls, path: Path) -> "Register":
        data = yaml.safe_load(Path(path).read_text()) or {}
        items = list(data.get("components") or []) + list(data.get("models") or [])
        out: dict[str, dict] = {}
        for item in items:
            if item["id"] in out:
                raise LicenceGateError(f"duplicate licence entry {item['id']}")
            out[item["id"]] = item
        return cls(out)

    def lint(self) -> list[str]:
        problems = []
        for cid, c in self.components.items():
            for field in REQUIRED:
                if field not in c or c[field] in (None, ""):
                    problems.append(f"{cid}: missing {field}")
            if c.get("status") not in ("verified", "unverified"):
                problems.append(f"{cid}: status must be verified or unverified")
        return problems

    def gate(self, component_ids: list[str], allow_noncommercial: bool = False) -> list[dict]:
        """Return the register entries for these components or raise.
        Blocks unknown, unverified and (by default) non-commercial components."""
        entries = []
        for cid in component_ids:
            c = self.components.get(cid)
            if c is None:
                raise LicenceGateError(f"component {cid!r} is not in licenses.yaml")
            if c.get("status") != "verified":
                raise LicenceGateError(f"licence for {cid!r} is not verified")
            if not c.get("commercial_use") and not allow_noncommercial:
                raise LicenceGateError(f"{cid!r} is not licensed for commercial use")
            entries.append(c)
        return entries


def build_passport(*, job_id: str, input_type: str, input_sha256: str | None, prompt: str | None,
                   backend_id: str, backend_version: str, seed: int, settings: dict,
                   components: list[dict], outputs: dict[str, str],
                   runtime: dict | None = None, kind: str = "mesh") -> dict:
    """Licence passport: what made this asset, under which licences, with which settings.
    The user id is deliberately left out so the file can be shared with the asset."""
    return {
        "schema": "loomform.passport/1",
        "job_id": job_id,
        "kind": kind,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "loomform_version": __version__,
        "backend": {"id": backend_id, "version": backend_version},
        "seed": seed,
        "settings": settings,
        "input": {
            "type": input_type,
            "sha256": input_sha256,
            "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest() if prompt else None,
        },
        "components": [
            {k: c.get(k) for k in ("id", "name", "kind", "code_license", "weights_license", "region_limits", "commercial_use", "source", "notes")}
            for c in components
        ],
        "outputs": outputs,
        "runtime": runtime or {},  # what the backend reports about the actual run (GPU, model revisions)
        "notice": "Record of the models and libraries used. It is not legal advice and does not grant any licence.",
    }


def passport_bytes(passport: dict) -> bytes:
    return json.dumps(passport, indent=2, sort_keys=True).encode()
