import { Suspense, lazy, useMemo, useState } from "react";
import { api, latest, type Job, type WindResult } from "./api";
import { Downloads, PassportBadge, useAction } from "./Common";
import { useJson } from "./hooks";
const Viewer = lazy(() => import("./Viewer"));

interface Props { scale_to_m: number; total_mass_kg: number; height_m: number; notes: string[];
  material: { name: string }; parts: { id: string; mass_kg: number }[]; joints: { a: string; b: string; type: string; strength_n: number }[] }
interface Report { breaking_wind_ms: number | null; wind_checks: { wind_ms: number; verdict: string; detached: number }[]; rig: { note: string } | null; notes: string[] }

export default function PropsPanel({ job }: { job: Job }) {
  const props = useJson<Props>(latest(job, "props")?.id);
  const report = useJson<Report>(latest(job, "report")?.id);
  const [explode, setExplode] = useState(0);
  const [wind, setWind] = useState(30);
  const [result, setResult] = useState<WindResult | null>(null);
  const [frame, setFrame] = useState(0);
  const [rigged, setRigged] = useState(false);
  const { busy, error, run } = useAction();
  const offsets = result?.frames[frame]?.parts ?? null;
  const model = rigged ? latest(job, "rigged_glb") : latest(job, "props_glb");
  const partMass = useMemo(() => props?.parts.map((p) => `${p.id.replace("part_", "")}: ${p.mass_kg.toFixed(1)} kg`).join(" · "), [props]);
  return (
    <>
      <Suspense fallback={<div className="viewer" />}>
        <Viewer assetId={model?.id ?? null} explode={rigged ? 0 : explode} offsets={rigged ? null : offsets} metresPerUnit={props?.scale_to_m ?? 1} />
      </Suspense>
      <div className="actions">
        <label className="inline">Pull apart <input type="range" min={0} max={1} step={0.05} value={explode} onChange={(e) => setExplode(Number(e.target.value))} disabled={rigged} /></label>
        {latest(job, "rigged_glb") && <label className="inline"><input type="checkbox" checked={rigged} onChange={(e) => setRigged(e.target.checked)} /> Show the sway rig</label>}
      </div>
      {props && <p className="small">{props.parts.length} pieces, {props.total_mass_kg.toFixed(1)} kg of {props.material.name}, {props.height_m} m tall, {props.joints.length} break points. <span className="muted">{partMass}</span></p>}
      {report && (
        <p className="small">{report.breaking_wind_ms !== null ? <>First break at about <strong>{report.breaking_wind_ms} m/s</strong> of steady wind. </> : "Nothing breaks below 150 m/s. "}
          {report.wind_checks.map((c) => `${c.wind_ms} m/s: ${c.verdict}`).join(" · ")}</p>
      )}
      <div className="windtest">
        <h3>Wind test</h3>
        <label className="inline">Wind {wind} m/s <input type="range" min={1} max={100} value={wind} onChange={(e) => setWind(Number(e.target.value))} /></label>
        <button disabled={busy} onClick={() => run(async () => { const r = await api.windTest(job.id, wind); setResult(r); setFrame(0); })}>Blow</button>
        {error && <p className="error" role="alert">{error}</p>}
        {result && (
          <>
            <p className={result.verdict === "intact" ? "ok" : "error"}><strong>{result.verdict}</strong>: {result.detached.length} of {result.detached.length + result.intact.length} pieces came loose{result.max_displacement_m ? `, the furthest moved ${result.max_displacement_m} m` : ""}.</p>
            <ul className="plain small">{result.events.map((e, i) => <li key={i}>{e.t}s at {e.wind_ms} m/s: {e.kind}, {e.parts.join(", ")}</li>)}</ul>
            <label className="inline">Replay <input type="range" min={0} max={Math.max(result.frames.length - 1, 0)} value={frame} onChange={(e) => setFrame(Number(e.target.value))} /></label>
          </>
        )}
      </div>
      {[...(props?.notes ?? []), ...(report?.notes ?? [])].map((n) => <p key={n} className="muted small">{n}</p>)}
      {report?.rig && <p className="notice small">{report.rig.note}</p>}
      <Downloads items={[{ label: "Pieces (GLB)", asset: latest(job, "props_glb") }, { label: "Physics data (JSON)", asset: latest(job, "props") },
        { label: "Rigged (GLB)", asset: latest(job, "rigged_glb") }, { label: "Report", asset: latest(job, "report") }, { label: "Licence passport", asset: latest(job, "passport") }]} />
      <PassportBadge job={job} />
    </>
  );
}
