import { useEffect, useState } from "react";
import { all, api, latest, type Job } from "./api";
import CodeSandbox, { type SandboxResult } from "./CodeSandbox";
import { Downloads, PassportBadge, useAction } from "./Common";
import { useBlobUrl, useJson } from "./hooks";

interface Report { gates: { pass: string; attempt: number; ok: boolean; errors: string[] }[] }
const CHECKLIST = ["The outline matches the picture", "The proportions match", "The colours match"];

export default function CodePanel({ job, onChange }: { job: Job; onChange: () => void }) {
  const revisions = all(job, "code");
  const current = latest(job, "code");
  const [source, setSource] = useState("");
  const [shown, setShown] = useState("");
  const [result, setResult] = useState<SandboxResult | null>(null);
  const [checks, setChecks] = useState<boolean[]>(CHECKLIST.map(() => false));
  const [notes, setNotes] = useState("");
  const { busy, error, run, setError } = useAction();
  const picture = useBlobUrl(job.input_asset_id);
  const report = useJson<Report>(latest(job, "report")?.id);
  const review = job.params.review as { approved: boolean; notes: string } | null | undefined;

  useEffect(() => {
    if (!current) return;
    let cancelled = false;
    api.assetText(current.id).then((t) => { if (!cancelled) { setSource(t); setShown(t); } }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [current?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  const dirty = source !== shown;
  return (
    <>
      <div className="sidebyside">
        <figure>
          {picture ? <img src={picture} alt="The source picture" /> : <div className="viewer-note-box">{job.prompt ? `“${job.prompt}”` : "No picture"}</div>}
          <figcaption className="muted small">Source</figcaption>
        </figure>
        <figure>
          {shown && <CodeSandbox code={shown} onResult={setResult} />}
          <figcaption className="muted small">Your code, running in a sandboxed frame</figcaption>
        </figure>
      </div>

      <label className="code-edit">Code (revision {revisions.length})
        <textarea value={source} onChange={(e) => { setSource(e.target.value); setError(null); }} spellCheck={false} rows={14} aria-label="Three.js code" />
      </label>
      <div className="actions">
        <button disabled={!dirty} onClick={() => setShown(source)}>Preview changes</button>
        <button disabled={busy || !dirty} onClick={() => run(async () => { await api.saveCode(job.id, source); setShown(source); onChange(); })}>Save as a new revision</button>
        <button disabled={!dirty} onClick={() => { setSource(shown); setError(null); }}>Undo edits</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <p className="muted small">Only plain <code>THREE.*</code> shapes, materials and short loops are allowed. The checker on the server reads your code before saving; it never runs it.</p>

      <div className="review">
        <h3>Side-by-side review</h3>
        {CHECKLIST.map((c, i) => (
          <label key={c} className="inline"><input type="checkbox" checked={checks[i]} onChange={(e) => setChecks(checks.map((v, j) => (j === i ? e.target.checked : v)))} /> {c}</label>
        ))}
        <input placeholder="Notes (optional)" value={notes} maxLength={500} onChange={(e) => setNotes(e.target.value)} />
        <div className="actions">
          <button disabled={busy || dirty || !checks.every(Boolean) || !!result?.problems.length || !!result?.error}
            onClick={() => run(async () => { await api.review(job.id, true, notes); onChange(); })}>Approve</button>
          <button className="danger" disabled={busy || dirty} onClick={() => run(async () => { await api.review(job.id, false, notes); onChange(); })}>Reject</button>
        </div>
        {review && <p className={review.approved ? "ok small" : "error small"}>{review.approved ? "Approved" : "Rejected"}{review.notes && `: ${review.notes}`}</p>}
        {dirty && <p className="muted small">Save or undo your edits before reviewing.</p>}
      </div>

      {report && (
        <details><summary className="small">Checks that ran on the server</summary>
          <ul className="plain small">{report.gates.map((g, i) => <li key={i} className={g.ok ? "ok" : "error"}>{g.pass} (try {g.attempt}): {g.ok ? "passed" : g.errors.join("; ")}</li>)}</ul>
        </details>
      )}
      <Downloads items={[{ label: "Code (.js)", asset: current }, { label: "Spec", asset: latest(job, "spec") }, { label: "Report", asset: latest(job, "report") }, { label: "Licence passport", asset: latest(job, "passport") }]} />
      <PassportBadge job={job} />
    </>
  );
}
