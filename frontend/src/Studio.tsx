import { Suspense, lazy, useCallback, useEffect, useState, type FormEvent } from "react";
import { api, formatBytes, imageOnly, isActive, type Job, type Me } from "./api";
const Viewer = lazy(() => import("./Viewer")); // keeps three.js out of the sign-in bundle

export default function Studio({ me, refreshMe }: { me: Me; refreshMe: () => void }) {
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [prompt, setPrompt] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [backend, setBackend] = useState(me.default_backend);

  const load = useCallback(async () => {
    try { setJobs(await api.jobs()); } catch { /* shown on next poll */ }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!jobs.some(isActive)) return;
    const t = setInterval(() => { load(); refreshMe(); }, 1500);
    return () => clearInterval(t);
  }, [jobs, load, refreshMe]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const job = await api.createJob({ ...(file ? { file } : { prompt }), backend });
      setPrompt(""); setFile(null);
      setSelected(job.id);
      await load(); refreshMe();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally { setBusy(false); }
  }

  const current = jobs.find((j) => j.id === selected) ?? null;
  const glb = current?.assets.find((a) => a.kind === "glb") ?? null;
  const passport = current?.assets.find((a) => a.kind === "passport") ?? null;
  const cutout = current?.assets.find((a) => a.kind === "cutout") ?? null;
  const { usage, limits } = me;

  return (
    <div className="studio">
      <section className="panel">
        <h2>New asset</h2>
        <form onSubmit={submit}>
          {me.backends.length > 1 && (
            <label>Model
              <select value={backend} onChange={(e) => { setBackend(e.target.value); setPrompt(""); }}>
                {me.backends.map((b) => <option key={b} value={b}>{b === "fake" ? "fake (test, no GPU)" : b}</option>)}
              </select>
            </label>
          )}
          {!imageOnly(backend) && (<>
          <label>Describe it
            <textarea value={prompt} onChange={(e) => setPrompt(e.target.value)} maxLength={me.upload.max_prompt_chars}
              disabled={!!file} placeholder="a weathered wooden crate with iron corners" rows={3} />
          </label>
          <p className="muted center">or</p>
          </>)}
          <label>Upload an image (PNG, JPEG or WebP, up to {formatBytes(me.upload.max_bytes)})
            <input type="file" accept="image/png,image/jpeg,image/webp" disabled={!!prompt}
              onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          </label>
          {error && <p className="error" role="alert">{error}</p>}
          <button disabled={busy || (!file && !prompt.trim())}>Generate</button>
        </form>
        <p className="muted small">
          Today: {usage.jobs_today}/{limits.daily_jobs} jobs, {Math.round(usage.gpu_seconds_today)}/{limits.daily_gpu_seconds} GPU seconds.
          Backend: <code>{me.default_backend}</code>
        </p>

        <h2>Your jobs</h2>
        <ul className="jobs">
          {jobs.length === 0 && <li className="muted">Nothing yet.</li>}
          {jobs.map((j) => (
            <li key={j.id} className={j.id === selected ? "sel" : ""}>
              <button className="row" onClick={() => setSelected(j.id)}>
                <span className="title">{j.prompt ?? "Image upload"}</span>
                <span className={`badge ${j.status}`}>{j.status}{isActive(j) ? ` · ${j.stage} ${Math.round(j.progress * 100)}%` : ""}</span>
              </button>
              {j.error && <p className="error small">{j.error}</p>}
            </li>
          ))}
        </ul>
      </section>

      <section className="panel stage">
        <Suspense fallback={<div className="viewer" />}><Viewer assetId={glb?.id ?? null} /></Suspense>
        {current && (
          <div className="actions">
            {glb && <a className="btn" href={api.assetUrl(glb.id)} download>Download GLB ({formatBytes(glb.size)})</a>}
            {cutout && <a className="btn" href={api.assetUrl(cutout.id)} target="_blank" rel="noreferrer">Cut-out</a>}
            {passport && <a className="btn" href={api.assetUrl(passport.id)} download>Licence passport</a>}
            {isActive(current) && <button onClick={async () => { await api.cancel(current.id); load(); }}>Cancel</button>}
            {!isActive(current) && <button className="danger" onClick={async () => { await api.remove(current.id); setSelected(null); load(); refreshMe(); }}>Delete</button>}
          </div>
        )}
        <p className="muted small">"fake" returns a placeholder shape. Real results come from the GPU backend and look only as good as the picture: the hidden sides are guesses.</p>
      </section>
    </div>
  );
}
