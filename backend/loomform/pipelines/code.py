"""Image or text -> a small, editable Three.js module, built in passes with a gate after each."""
import json

from ..codegen import gates, templates
from ..codegen.backends import CodeInput
from ..licensing import LicenceGateError
from .io import JobFailed, JobIO

MAX_TRIES = 3


def run(io: JobIO) -> None:
    ctx, job = io.ctx, io.job
    be = ctx.code_backends.get(job.backend)
    if be is None:
        raise LicenceGateError(f"code backend {job.backend!r} is not enabled")
    prov = be.provenance()
    comps = ctx.register.gate(prov.components)

    if not io.has("spec"):
        io.checkpoint()
        io.report("spec", 0.1)
        try:
            spec = be.make_spec(CodeInput(job.prompt, io.input_image()))
        except ValueError as e:
            raise JobFailed(f"Could not work out what to build: {e}") from e
        if len(json.dumps(spec)) > 20_000:
            raise JobFailed("The spec is too large.")
        io.set("spec", spec)
    spec = io.get("spec")

    snippets: dict[str, list[str]] = dict(io.get("snippets") or {})
    gate_log: list[dict] = list(io.get("gate_log") or [])
    for i, name in enumerate(templates.ORDER):
        if name in snippets:
            continue
        io.checkpoint()
        io.report(f"pass: {name}", 0.2 + 0.2 * i)
        feedback: list[str] | None = None
        for attempt in range(1, MAX_TRIES + 1):
            lines = [str(x) for x in be.write_pass(spec, name, snippets, feedback)]
            res = gates.check(templates.assemble(spec, {**snippets, name: lines}, upto=name), partial=True)
            gate_log.append({"pass": name, "attempt": attempt, **res.as_dict()})
            if res.ok:
                break
            feedback = res.errors
        else:
            raise JobFailed(f"The {name} pass did not pass the safety check: {feedback[0]}")
        snippets[name] = lines
        io.set("snippets", snippets)
        io.set("gate_log", gate_log)

    code = templates.assemble(spec, snippets, backend=f"{prov.backend_id}/{prov.backend_version}")
    final = gates.check(code)
    gate_log.append({"pass": "final", "attempt": 1, **final.as_dict()})
    if not final.ok:
        raise JobFailed(f"The finished code did not pass the safety check: {final.errors[0]}")

    io.report("saving", 0.9)
    io.store("code", code.encode(), "text/javascript", "js")
    io.store("spec", json.dumps(spec, indent=2).encode(), "application/json", "json")
    report = {"backend": prov.backend_id, "gates": gate_log, "stats": final.stats, "passes": list(snippets),
              "note": "The code was only read by a checker on the server. It runs in your browser, in a sandboxed frame."}
    io.store("report", json.dumps(report, indent=2).encode(), "application/json", "json")
    code_asset = io.assets_of(job.id, "code")[-1]
    io.write_passport(components=comps, backend_id=prov.backend_id, backend_version=prov.backend_version,
                      settings=prov.settings, outputs={"code_sha256": code_asset.sha256, "code_bytes": code_asset.size},
                      runtime={"gates": [{"pass": g["pass"], "ok": g["ok"]} for g in gate_log]}, input_sha256=io.input_sha256())
    io.finish()
