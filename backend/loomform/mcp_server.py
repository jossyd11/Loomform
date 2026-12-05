"""Loomform as an MCP server, so an AI agent can ask for assets, wait for them, and check them.

  LOOMFORM_URL=https://your-loomform LOOMFORM_TOKEN=lf_... python -m loomform.mcp_server

It talks to the same API as the web app, with your personal token, so your limits, the
licence gate and the licence passports all apply. Files are only written inside
LOOMFORM_MCP_DIR (default ./loomform-out)."""
import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from .client import ApiError, LoomformClient

INSTRUCTIONS = (
    "Loomform makes game-ready 3D assets from a picture or a sentence. Typical order: loomform_generate_mesh "
    "(a picture, or text which first makes four concept pictures), loomform_approve_concept if it asks, "
    "loomform_finish_model for LODs, colliders and a confidence map, loomform_make_props for breakable pieces, "
    "then loomform_check_asset and loomform_download. Jobs take minutes. Results labelled simulated are placeholders, not real models. "
    "Never claim an asset is licence-safe without reading its passport (loomform_check_asset shows it)."
)


def _brief(job: dict) -> dict:
    out = {k: job[k] for k in ("id", "kind", "status", "stage", "progress", "error") if k in job}
    out["files"] = sorted({a["kind"] for a in job.get("assets", [])})
    if job.get("status") == "awaiting_approval":
        out["next_step"] = "Call loomform_approve_concept with the index (0 to 3) of the concept picture you choose. Download the concept files to look at them."
    return out


def build_server(client: LoomformClient, workdir: Path, wait_seconds: float = 600.0) -> MCPServer:
    workdir = Path(workdir).resolve()
    server = MCPServer("loomform", instructions=INSTRUCTIONS)

    def inside(rel: str) -> Path:
        p = (workdir / rel).resolve()
        if workdir not in p.parents and p != workdir:
            raise ValueError(f"Files can only be written inside {workdir}.")
        return p

    def done(job: dict, wait: bool, timeout: float | None) -> dict:
        if wait:
            job = client.wait(job["id"], timeout or wait_seconds)
        return _brief(job)

    @server.tool()
    def loomform_whoami() -> dict:
        """Who you are signed in as, your daily limits and usage, and which backends are available."""
        me = client.me()
        return {k: me[k] for k in ("email", "limits", "usage", "backends", "default_backend")}

    @server.tool()
    def loomform_suggest_route(image_path: str) -> dict:
        """Hint whether a picture suits the 3D mesh route or the procedural-code route (simple image statistics, not a guarantee)."""
        return client.suggest_route(image_path)

    @server.tool()
    def loomform_generate_mesh(image_path: str | None = None, prompt: str | None = None, backend: str | None = None,
                               wait: bool = True, timeout_s: float | None = None) -> dict:
        """Make a textured GLB from a picture (image_path) or from text (prompt). Text first makes four concept pictures and then waits for loomform_approve_concept."""
        return done(client.generate(image_path, prompt, backend), wait, timeout_s)

    @server.tool()
    def loomform_approve_concept(job_id: str, index: int, wait: bool = True, timeout_s: float | None = None) -> dict:
        """Choose concept picture 0 to 3 for a text job. This starts the 3D step and uses GPU budget."""
        return done(client.approve(job_id, index), wait, timeout_s)

    @server.tool()
    def loomform_regenerate_concepts(job_id: str, wait: bool = True) -> dict:
        """Ask for four new concept pictures (at most a few times per job)."""
        return done(client.regenerate(job_id), wait, None)

    @server.tool()
    def loomform_job_status(job_id: str) -> dict:
        """Current status, stage, progress and the kinds of files a job has."""
        return _brief(client.job(job_id))

    @server.tool()
    def loomform_wait(job_id: str, timeout_s: float = 600.0) -> dict:
        """Wait until a job finishes (or needs approval, or the time is up)."""
        return _brief(client.wait(job_id, timeout_s))

    @server.tool()
    def loomform_finish_model(job_id: str, lod0_faces: int = 40000, max_mb: float = 5.0, collider: str = "decomposed",
                              project_source: bool = True, wait: bool = True) -> dict:
        """Clean a finished mesh, make LODs and colliders, paint the source picture's pixels on, and map which surfaces were seen or guessed."""
        return done(client.finish(job_id, lod0_faces=lod0_faces, max_mb=max_mb, collider=collider, project_source=project_source), wait, None)

    @server.tool()
    def loomform_make_props(job_id: str, height_m: float = 1.0, material: str = "wood", pieces: int = 8, fragility: str = "normal",
                            ground: str = "resting", rig: str = "none", wait: bool = True) -> dict:
        """Split a finished mesh into breakable pieces with mass, joint strengths and colliders. rig='sway' adds a bending chain and a sway animation (needs review)."""
        return done(client.props(job_id, height_m=height_m, material=material, pieces=pieces, fragility=fragility, ground=ground, rig=rig), wait, None)

    @server.tool()
    def loomform_wind_test(job_id: str, wind_ms: float, duration_s: float = 6.0) -> dict:
        """Blow a wind (metres per second) at a props job. Returns which pieces come loose and when. A sanity check, not engine physics."""
        r = client.wind_test(job_id, wind_ms, duration_s)
        return {k: r[k] for k in ("wind_ms", "verdict", "detached", "intact", "events", "max_displacement_m", "breaking_wind_ms")}

    @server.tool()
    def loomform_generate_code(image_path: str | None = None, prompt: str | None = None, wait: bool = True) -> dict:
        """Make a small editable Three.js model (a build(THREE) function) from a picture or a sentence."""
        return done(client.code(image_path, prompt), wait, None)

    @server.tool()
    def loomform_make_parallax(image_path: str | None = None, parent_job_id: str | None = None, seconds: float = 4.0,
                               amplitude: float = 0.02, wait: bool = True) -> dict:
        """Make a looping depth-parallax MP4 from a picture, or from the picture behind a finished 3D job (parent_job_id)."""
        return done(client.parallax(image_path, parent_job_id, seconds=seconds, amplitude=amplitude), wait, None)

    @server.tool()
    def loomform_download(job_id: str, kind: str, dest: str) -> dict:
        """Save one of a job's files (glb, lod0, lod1, lod2, collider, confidence, report, passport, code, video, props, props_glb, rigged_glb, concept...) to dest, a path inside the output folder."""
        return client.download(job_id, kind, inside(dest))

    @server.tool()
    def loomform_check_asset(job_id: str) -> dict:
        """Check a finished job: are the 3D files structurally valid, how many faces and bytes, is there a licence passport, is every component cleared for commercial use, is it only a simulated placeholder."""
        return client.check(job_id)

    return server


def main() -> None:
    url, token = os.environ.get("LOOMFORM_URL", ""), os.environ.get("LOOMFORM_TOKEN", "")
    if not url or not token:
        raise SystemExit("Set LOOMFORM_URL and LOOMFORM_TOKEN (make a token in the web app under Tokens).")
    build_server(LoomformClient(url, token), Path(os.environ.get("LOOMFORM_MCP_DIR", "./loomform-out"))).run()


if __name__ == "__main__":
    main()
