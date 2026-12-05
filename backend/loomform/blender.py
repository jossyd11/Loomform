"""Run the scripts in blender_scripts/ in a separate Blender process. Blender is GPL software;
Loomform only starts it as a program and talks to it through files and one line of JSON.
Generated JavaScript is never involved here, only meshes that Loomform or its GPU worker made."""
import json
import logging
import os
import shlex
import subprocess
import tempfile
from pathlib import Path

from .config import Settings

log = logging.getLogger("loomform.blender")
SCRIPTS = Path(__file__).parent / "blender_scripts"


class BlenderUnavailable(RuntimeError):
    pass


class BlenderFailed(RuntimeError):
    pass


def available(settings: Settings) -> bool:
    return bool(settings.blender_cmd.strip())


def run_script(settings: Settings, script: str, args: list[str], timeout: int | None = None) -> dict:
    """Runs blender_scripts/<script> with args and returns the JSON the script printed."""
    if not available(settings):
        raise BlenderUnavailable("Blender is not configured. Set LOOMFORM_BLENDER_CMD, for example "
                                 "'blender --background --factory-startup --python'.")
    path = SCRIPTS / script
    if not path.is_file() or "/" in script or ".." in script:
        raise BlenderFailed(f"unknown script {script!r}")
    cmd = shlex.split(settings.blender_cmd) + [str(path), "--", *args]
    with tempfile.TemporaryDirectory(prefix="lf-blender-") as home:
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "LD_LIBRARY_PATH", "LANG")}
        env["HOME"] = home  # Blender writes config and caches; keep them out of the user's real home
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout or settings.blender_timeout_seconds,
                               env=env, cwd=home, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired as e:
            raise BlenderFailed("Blender took too long") from e
    out = r.stdout or ""
    for line in out.splitlines():
        if line.startswith("LOOMFORM_ERROR "):
            raise BlenderFailed(json.loads(line[len("LOOMFORM_ERROR "):]).get("error", "Blender failed"))
    for line in reversed(out.splitlines()):
        if line.startswith("LOOMFORM_RESULT "):
            return json.loads(line[len("LOOMFORM_RESULT "):])
    log.error("blender exit=%s stderr=%s", r.returncode, (r.stderr or "")[-2000:])
    raise BlenderFailed(f"Blender produced no result (exit code {r.returncode})")
