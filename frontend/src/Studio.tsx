import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { KIND_LABEL, api, formatBytes, imageOnly, isActive, type Job, type Me, type RouteHint } from "./api";
import { useAction } from "./Common";
import CodePanel from "./CodePanel";
import ConceptPicker from "./ConceptPicker";
import FinishPanel from "./FinishPanel";
import MeshPanel from "./MeshPanel";
import ParallaxPanel from "./ParallaxPanel";
import PropsPanel from "./PropsPanel";

type Route = "mesh" | "code" | "motion";

export default function Studio({ me, refreshMe }: { me: Me; refreshMe: () => void }) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [route, setRoute] = useState<Route>("mesh");
  const [prompt, setPrompt] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [fileKey, setFileKey] = useState(0); // a new key empties the file box after a job is sent
  const [backend, setBackend] = useState(me.default_backend);
  const [hint, setHint] = useState<RouteHint | null>(null);
  const { busy, error, run, setError } = useAction();

  const load = useCallback(async () => { try { setJobs(await api.jobs()); } catch { /* shown on the next poll */ } }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!jobs.some(isActive)) return;
    const t = setInterval(() => { load(); refreshMe(); }, 1500);
    return () => clearInterval(t);
  }, [jobs, load, refreshMe]);
  const changed = useCallback(() => { load(); refreshMe(); }, [load, refreshMe]);

  const current = jobs.find((j) => j.id === selected) ?? null;
  const children = useMemo(() => jobs.filter((j) => j.parent_job_id === current?.id), [jobs, current?.id]);
  const textNeedsConcepts = route === "mesh" && !!prompt.trim() && imageOnly(me, backend);
  const canText = route !== "motion" && !file;
  const canFile = !(route !== "motion" && prompt.trim());

  function pick(f: File | null) {
    setFile(f);
    setHint(null);
    if (f && route !== "motion") api.suggestRoute(f).then(setHint).catch(() => undefined);
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    run(async () => {
      let job: Job;
      if (route === "mesh") job = await api.createJob({ ...(file ? { file } : { prompt }), backend });
      else if (route === "code") job = await api.createCode(file ? { file } : { prompt });
      else {
        if (!file) throw new Error("Choose a picture to animate.");
        job = await api.createParallax({ file });
      }
      setPrompt(""); setFile(null); setFileKey((k) => k + 1); setHint(null); setSelected(job.id);
      changed();
    });
  }

  const { usage, limits } = me;
  const ready = route === "motion" ? !!file : !!file || !!prompt.trim();
  return (
    <div className="studio">
      <section className="panel">
        <h2>New asset</h2>
        <div className="tabs" role="tablist">
          {([["mesh", "3D model"], ["code", "Code"], ["motion", "Motion"]] as const).map(([r, label]) => (
            <button key={r} role="tab" aria-selected={route === r} className={route === r ? "active" : ""} onClick={() => { setRoute(r); setError(null); setHint(null); if (r === "motion") setPrompt(""); }}
              disabled={r === "motion" && !me.features.video}>{label}</button>
          ))}
        </div>
        <p className="muted small">{route === "mesh" ? "A textured GLB for games." : route === "code" ? "A small Three.js model you can edit and keep in git." : "A looping depth-parallax video from one picture."}</p>
        <form onSubmit={submit}>
          {route === "mesh" && me.backends.length > 1 && (
            <label>Model
              <select value={backend} onChange={(e) => setBackend(e.target.value)}>
                {me.backends.map((b) => <option key={b} value={b}>{b === "fake" ? "fake (test, no GPU)" : b}</option>)}
              </select>
            </label>
          )}
          {route !== "motion" && (
            <label>Describe it
              <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={me.upload.max_prompt_chars} disabled={!canText}
                placeholder="a weathered wooden crate with iron corners" rows={3} />
            </label>
          )}
          {textNeedsConcepts && <p className="muted small">Text first makes four concept pictures. You choose one before any 3D work starts.</p>}
          {route !== "motion" && <p className="muted center small">or</p>}
          <label>Upload a picture (PNG, JPEG or WebP, up to {formatBytes(me.upload.max_bytes)})
            <input key={fileKey} type="file" accept="image/png,image/jpeg,image/webp" disabled={!canFile} onChange={(e) => pick(e.target.files?.[0] ?? null)} />
          </label>
          {hint && route !== "motion" && (
            <p className="hint small">Hint: this looks like a <strong>{hint.route === "code" ? "hard-surface" : "organic or detailed"}</strong> picture ({hint.reason}). {hint.route !== route && (
              <button type="button" className="link" onClick={() => setRoute(hint.route)}>Switch to the {hint.route === "code" ? "Code" : "3D model"} route</button>)}</p>
          )}
          {error && <p className="error" role="alert">{error}</p>}
          <button disabled={busy || !ready}>Generate</button>
        </form>
        <p className="muted small">Today: {usage.jobs_today}/{limits.daily_jobs} jobs, {Math.round(usage.gpu_seconds_today)}/{limits.daily_gpu_seconds} GPU seconds.</p>

        <h2>Your jobs</h2>
        <ul className="jobs">
          {jobs.length === 0 && <li className="muted">Nothing yet.</li>}
          {jobs.map((j) => (
            <li key={j.id} className={j.id === selected ? "sel" : ""}>
              <button className="row" onClick={() => setSelected(j.id)}>
                <span className="title"><span className="kind">{KIND_LABEL[j.kind]}</span> {j.prompt ?? (j.parent_job_id ? "from another job" : "picture")}</span>
                <span className={`badge ${j.status}`}>{j.status === "awaiting_approval" ? "needs you" : j.status}{isActive(j) ? ` · ${j.stage} ${Math.round(j.progress * 100)}%` : ""}</span>
              </button>
              {j.error && <p className="error small">{j.error}</p>}
            </li>
          ))}
        </ul>
      </section>

      <section className="panel stage">
        {!current && <p className="muted center">Pick a job, or make a new one.</p>}
        {current && <JobDetail job={current} me={me} children={children} onChange={changed} onOpen={setSelected} />}
      </section>
    </div>
  );
}

function JobDetail({ job, me, children, onChange, onOpen }: { job: Job; me: Me; children: Job[]; onChange: () => void; onOpen: (id: string) => void }) {
  const { busy, run } = useAction();
  const active = isActive(job);
  return (
    <>
      <h2>{KIND_LABEL[job.kind]} <span className={`badge ${job.status}`}>{job.status === "awaiting_approval" ? "needs you" : job.status}</span></h2>
      {active && <p className="muted">{job.stage} · {Math.round(job.progress * 100)}%</p>}
      {job.status === "failed" && <p className="error" role="alert">{job.error}</p>}
      {job.status === "awaiting_approval" && <ConceptPicker job={job} onChange={onChange} />}
      {job.status === "succeeded" && (job.kind === "mesh" || job.kind === "text3d") && <MeshPanel job={job} me={me} children={children} onChange={onChange} onOpen={onOpen} />}
      {job.status === "succeeded" && job.kind === "finish" && <FinishPanel job={job} />}
      {job.status === "succeeded" && job.kind === "code" && <CodePanel job={job} onChange={onChange} />}
      {job.status === "succeeded" && job.kind === "parallax" && <ParallaxPanel job={job} />}
      {job.status === "succeeded" && job.kind === "props" && <PropsPanel job={job} />}
      <div className="actions">
        {active && <button disabled={busy} onClick={() => run(async () => { await api.cancel(job.id); onChange(); })}>Cancel</button>}
        {!active && <button className="danger" disabled={busy} onClick={() => run(async () => { await api.remove(job.id); onOpen(""); onChange(); })}>Delete</button>}
      </div>
    </>
  );
}
