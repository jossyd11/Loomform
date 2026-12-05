import { useEffect, useState } from "react";
import { all, api, type Job } from "./api";
import { useAction } from "./Common";

export default function ConceptPicker({ job, onChange }: { job: Job; onChange: () => void }) {
  const concepts = all(job, "concept");
  const [urls, setUrls] = useState<string[]>([]);
  const { busy, error, run } = useAction();
  const rounds = Number(job.params.round ?? 0);

  useEffect(() => {
    let cancelled = false;
    const made: string[] = [];
    Promise.all(concepts.map((c) => api.assetBlob(c.id))).then((blobs) => {
      if (cancelled) return;
      blobs.forEach((b) => made.push(URL.createObjectURL(b)));
      setUrls([...made]);
    }).catch(() => undefined);
    return () => { cancelled = true; made.forEach((u) => URL.revokeObjectURL(u)); };
  }, [concepts.map((c) => c.id).join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="concepts">
      <h2>Pick a concept</h2>
      <p className="muted small">“{job.prompt}”. Only this step has been paid for. Choose the picture that looks right and the 3D step will start from it. If none is right, cancel, or ask for four new ones.</p>
      <div className="grid4">
        {urls.map((u, i) => (
          <figure key={u}>
            <img src={u} alt={`Concept ${i + 1}`} />
            <button disabled={busy} onClick={() => run(async () => { await api.approve(job.id, i); onChange(); })}>Use this one</button>
          </figure>
        ))}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="actions">
        <button disabled={busy} onClick={() => run(async () => { await api.regenerate(job.id); onChange(); })}>Four new ones{rounds ? ` (round ${rounds + 1})` : ""}</button>
        <button className="danger" disabled={busy} onClick={() => run(async () => { await api.cancel(job.id); onChange(); })}>Cancel</button>
      </div>
    </div>
  );
}
