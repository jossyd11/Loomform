import { Suspense, lazy, useState } from "react";
import { latest, type Job } from "./api";
import { Downloads, PassportBadge } from "./Common";
import { useBlobUrl, useJson } from "./hooks";
const ParallaxPreview = lazy(() => import("./ParallaxPreview")); // three.js loads only when the live preview is switched on

interface Report { size: number[]; frames: number; fps: number; seconds: number; depth: { source?: string; camera_iou?: number }; loop_seam_ratio: number; seamless: boolean; notes: string[]; amplitude: number; focus: number }

export default function ParallaxPanel({ job }: { job: Job }) {
  const video = useBlobUrl(latest(job, "video")?.id);
  const depthUrl = useBlobUrl(latest(job, "depth")?.id);
  const report = useJson<Report>(latest(job, "report")?.id);
  const [live, setLive] = useState(false);
  const poster = latest(job, "poster");
  const depth = latest(job, "depth");
  return (
    <>
      {video && <video src={video} controls loop autoPlay muted playsInline className="video" />}
      <div className="actions">
        <label className="inline"><input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Live preview in the browser (approximate)</label>
      </div>
      {live && poster && depth && <Suspense fallback={<p className="muted small">Loading…</p>}><ParallaxPreview colorId={poster.id} depthId={depth.id} amplitude={report?.amplitude} focus={report?.focus} /></Suspense>}
      {report && (
        <div className="report small">
          <p>{report.size[0]}×{report.size[1]}, {report.seconds}s at {report.fps} fps. Depth from <strong>{report.depth.source}</strong>
            {report.depth.camera_iou !== undefined && ` (model lined up with the picture: ${Math.round(report.depth.camera_iou * 100)}%)`}.</p>
          <p className={report.seamless ? "ok" : "error"}>{report.seamless ? "Loops without a visible jump." : "The loop may show a small jump."} (end-to-start step is {report.loop_seam_ratio}× a normal step)</p>
          {report.notes.map((n) => <p key={n} className="muted">{n}</p>)}
        </div>
      )}
      {depthUrl && <details><summary className="small">Depth map</summary><img src={depthUrl} alt="Depth map: light is near, dark is far" className="depth" /></details>}
      <Downloads items={[{ label: "Video (MP4)", asset: latest(job, "video") }, { label: "Depth map", asset: depth }, { label: "Report", asset: latest(job, "report") }, { label: "Licence passport", asset: latest(job, "passport") }]} />
      <PassportBadge job={job} />
    </>
  );
}
