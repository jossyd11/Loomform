"""Fails if a declared dependency has no verified entry in licenses.yaml.
Runs in CI and from the Kiro hook whenever a dependency file changes.
Only direct dependencies are checked; see DECISIONS.md for transitive ones."""
import json
import re
import sys
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def py_names() -> set[str]:
    names = set()
    for f in ("backend/pyproject.toml", "gpu_worker/pyproject.toml"):
        if (ROOT / f).exists():
            names |= _py_file(ROOT / f)
    return names


def _py_file(path: Path) -> set[str]:
    """Every dependency named in a pyproject.toml: main, optional extras and anything else listed."""
    project = tomllib.loads(path.read_text()).get("project", {})
    specs = list(project.get("dependencies", []))
    for extra in project.get("optional-dependencies", {}).values():
        specs += extra
    names = set()
    for spec in specs:
        m = re.match(r"\s*([A-Za-z0-9_.\-]+)", spec)
        if m and m.group(1).lower() != "loomform":  # our own packages are not third-party
            names.add(m.group(1).lower().replace("_", "-"))
    return names


def js_names() -> set[str]:
    pkg = json.loads((ROOT / "frontend/package.json").read_text())
    return set(pkg.get("dependencies", {})) | set(pkg.get("devDependencies", {}))


def main() -> int:
    data = yaml.safe_load((ROOT / "licenses.yaml").read_text())
    listed: dict[str, dict] = {}
    for item in (data.get("components") or []) + (data.get("models") or []):
        for p in item.get("packages", []):
            listed[p.lower().replace("_", "-")] = item
    problems = []
    for name in sorted(py_names() | js_names()):
        item = listed.get(name.lower().replace("_", "-"))
        if item is None:
            problems.append(f"{name}: no entry in licenses.yaml (unknown licence = do not add; ask the owner)")
        elif item.get("status") != "verified":
            problems.append(f"{name}: licence not verified")
    if problems:
        print("\n".join(problems))
        return 1
    print(f"licences OK for {len(py_names() | js_names())} direct dependencies")
    return 0


if __name__ == "__main__":
    sys.exit(main())
