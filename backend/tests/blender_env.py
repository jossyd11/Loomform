"""Finds a Blender for the tests. In the development sandbox Blender is the `bpy` Python
module in its own virtual environment. On a normal machine set LOOMFORM_TEST_BLENDER_CMD."""
import os
from pathlib import Path

CANDIDATES = [Path("/projects/sandbox/.venv-bpy/bin/python")]


def blender_cmd() -> str | None:
    env = os.environ.get("LOOMFORM_TEST_BLENDER_CMD")
    if env:
        return env
    for c in CANDIDATES:
        if c.exists():
            return str(c)
    return None
