import { useState } from "react";
import { api, formatBytes, type AssetInfo, type Job } from "./api";
import { usePassport } from "./hooks";

export function Downloads({ items }: { items: { label: string; asset: AssetInfo | null }[] }) {
  return (
    <div className="actions">
      {items.filter((i) => i.asset).map((i) => (
        <a key={i.label} className="btn" href={api.assetUrl(i.asset!.id)} download>{i.label} ({formatBytes(i.asset!.size)})</a>
      ))}
    </div>
  );
}

/** Says out loud when a result is a placeholder, and what licences stand behind it. */
export function PassportBadge({ job }: { job: Job }) {
  const p = usePassport(job);
  const [open, setOpen] = useState(false);
  if (!p) return null;
  const simulated = p.runtime?.simulated;
  const blocked = p.components.filter((c) => !c.commercial_use);
  return (
    <div className="passport">
      {simulated && <p className="notice small">This is a <strong>placeholder</strong> from a test backend, not a real generated model.</p>}
      {blocked.length > 0 && <p className="error small">Not cleared for commercial use: {blocked.map((c) => c.id).join(", ")}</p>}
      <button className="link" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} licence passport ({p.components.length} components)</button>
      {open && (
        <ul className="plain small">
          {p.components.map((c) => (
            <li key={c.id}><strong>{c.name ?? c.id}</strong>: code {c.code_license}; weights {c.weights_license}; regions: {c.region_limits}</li>
          ))}
          {p.components.length === 0 && <li>No models or libraries beyond the basics are recorded for this result.</li>}
        </ul>
      )}
    </div>
  );
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try { return await fn(); } catch (e) { setError(e instanceof Error ? e.message : "Something went wrong."); return undefined; } finally { setBusy(false); }
  }
  return { busy, error, run, setError };
}
