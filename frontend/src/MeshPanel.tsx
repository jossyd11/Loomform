import { Suspense, lazy, useState } from "react";
import { api, latest, type Job, type Me } from "./api";
import { Downloads, PassportBadge, useAction } from "./Common";
const Viewer = lazy(() => import("./Viewer"));

const MATERIALS = ["wood", "stone", "glass", "metal", "plastic", "plant", "ceramic"];

export default function MeshPanel({ job, me, children, onChange, onOpen }: { job: Job; me: Me; children: Job[]; onChange: () => void; onOpen: (id: string) => void }) {
  const glb = latest(job, "glb");
  const { busy, error, run } = useAction();
  const [propsOpen, setPropsOpen] = useState(false);
  const [height, setHeight] = useState(1);
  const [material, setMaterial] = useState("wood");
  const [pieces, setPieces] = useState(8);
  const [fragility, setFragility] = useState("normal");
  const [ground, setGround] = useState("resting");
  const [rig, setRig] = useState(false);
  const done = job.status === "succeeded";
  const start = (fn: () => Promise<Job>) => run(async () => { const j = await fn(); onChange(); onOpen(j.id); });
  return (
    <>
      <Suspense fallback={<div className="viewer" />}><Viewer assetId={glb?.id ?? null} /></Suspense>
      <Downloads items={[{ label: "GLB", asset: glb }, { label: "Cut-out", asset: latest(job, "cutout") }, { label: "Licence passport", asset: latest(job, "passport") }]} />
      {done && glb && (
        <div className="next">
          <h3>Next</h3>
          <div className="actions">
            {me.features.finish && <button disabled={busy} onClick={() => start(() => api.finish(job.id))}>Finish for games (LODs, colliders, source pixels)</button>}
            {me.features.props && <button disabled={busy} onClick={() => setPropsOpen(!propsOpen)}>Make breakable…</button>}
            {me.features.video && job.input_asset_id && <button disabled={busy} onClick={() => start(() => api.createParallax({ parent_job_id: job.id }))}>Looping parallax video</button>}
          </div>
          {propsOpen && (
            <div className="subform">
              <label>Real height in metres<input type="number" min={0.02} max={100} step={0.1} value={height} onChange={(e) => setHeight(Number(e.target.value))} /></label>
              <label>Material<select value={material} onChange={(e) => setMaterial(e.target.value)}>{MATERIALS.map((m) => <option key={m}>{m}</option>)}</select></label>
              <label>Pieces<input type="number" min={2} max={24} value={pieces} onChange={(e) => setPieces(Number(e.target.value))} /></label>
              <label>Fragility<select value={fragility} onChange={(e) => setFragility(e.target.value)}><option>sturdy</option><option>normal</option><option>fragile</option></select></label>
              <label>Ground<select value={ground} onChange={(e) => setGround(e.target.value)}><option value="resting">resting (a crate on the ground)</option><option value="rooted">rooted (a plant or tree)</option><option value="bolted">bolted down</option></select></label>
              <label className="inline"><input type="checkbox" checked={rig} onChange={(e) => setRig(e.target.checked)} /> Add a swaying rig (needs review)</label>
              <button disabled={busy} onClick={() => start(() => api.props(job.id, { height_m: height, material, pieces, fragility, ground, rig: rig ? "sway" : "none" }))}>Split into pieces</button>
            </div>
          )}
          {error && <p className="error" role="alert">{error}</p>}
          {children.length > 0 && (
            <p className="small">Made from this model: {children.map((c) => (
              <button key={c.id} className="link" onClick={() => onOpen(c.id)}>{c.kind} ({c.status})</button>
            ))}</p>
          )}
        </div>
      )}
      <PassportBadge job={job} />
    </>
  );
}
