import { useState } from "react";
import { Suspense, lazy } from "react";
import { latest, type Job } from "./api";
import { Downloads, PassportBadge } from "./Common";
import { useJson } from "./hooks";
const Viewer = lazy(() => import("./Viewer"));

interface Report {
  game_ready: boolean; warnings: string[];
  lods: Record<string, { faces: number; bytes: number; texture_px: number; texture_format: string; over_budget?: boolean }>;
  gates: Record<string, { ok: boolean; value: number; limit: number }>;
  projection: { applied: boolean; reason?: string; seen_fraction?: number; guessed_fraction?: number; needs_back_view?: boolean; camera_iou?: number };
  collider: { kind: string; shapes: number };
}

export default function FinishPanel({ job }: { job: Job }) {
  const [lod, setLod] = useState<"lod0" | "lod1" | "lod2">("lod0");
  const [confidence, setConfidence] = useState(false);
  const [collider, setCollider] = useState(false);
  const report = useJson<Report>(latest(job, "report")?.id);
  const model = latest(job, lod);
  const fmt = (b: number) => `${(b / 1e6).toFixed(2)} MB`;
  return (
    <>
      <Suspense fallback={<div className="viewer" />}>
        <Viewer assetId={model?.id ?? null} overlayAssetId={latest(job, "confidence")?.id} showOverlay={confidence && lod === "lod0"}
          colliderAssetId={collider ? latest(job, "collider_glb")?.id : null} />
      </Suspense>
      <div className="actions">
        {(["lod0", "lod1", "lod2"] as const).map((l) => <button key={l} className={lod === l ? "active" : ""} onClick={() => setLod(l)}>{l.toUpperCase()}{report ? ` · ${report.lods[l]?.faces.toLocaleString()} faces` : ""}</button>)}
        <label className="inline"><input type="checkbox" checked={confidence} disabled={lod !== "lod0"} onChange={(e) => setConfidence(e.target.checked)} /> Seen (green) vs guessed (red)</label>
        <label className="inline"><input type="checkbox" checked={collider} onChange={(e) => setCollider(e.target.checked)} /> Colliders</label>
      </div>
      {report && (
        <div className="report">
          <p className={report.game_ready ? "ok" : "error"}><strong>{report.game_ready ? "Within the game-ready budget" : "Over budget"}</strong>
            {" "}· LOD0 {report.lods.lod0.faces.toLocaleString()} faces (limit {report.gates.lod0_faces.limit.toLocaleString()}), {fmt(report.lods.lod0.bytes)} (limit {fmt(report.gates.lod0_bytes.limit)})</p>
          {report.projection.applied
            ? <p className="small">Source pixels painted on. {Math.round((report.projection.seen_fraction ?? 0) * 100)}% of the surface was seen in your picture; {Math.round((report.projection.guessed_fraction ?? 0) * 100)}% is the model's guess.{report.projection.needs_back_view && " Upload a picture of the back to improve it."}</p>
            : <p className="small muted">Source pixels not applied: {report.projection.reason}</p>}
          <p className="small muted">Collision: {report.collider.shapes} {report.collider.kind} shape(s). Colliders are named UCX_/UBX_ for Unreal; the JSON has the raw shapes.</p>
          {report.warnings.map((w) => <p key={w} className="error small">{w}</p>)}
        </div>
      )}
      <Downloads items={[{ label: "LOD0 GLB", asset: latest(job, "lod0") }, { label: "LOD1", asset: latest(job, "lod1") }, { label: "LOD2", asset: latest(job, "lod2") },
        { label: "Colliders (GLB)", asset: latest(job, "collider_glb") }, { label: "Colliders (JSON)", asset: latest(job, "collider") },
        { label: "Confidence map", asset: latest(job, "confidence") }, { label: "Report", asset: latest(job, "report") }, { label: "Licence passport", asset: latest(job, "passport") }]} />
      <PassportBadge job={job} />
    </>
  );
}
