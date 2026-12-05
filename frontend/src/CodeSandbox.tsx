import { useEffect, useRef, useState } from "react";
import type { Metrics } from "./sandbox/core";

export interface SandboxResult { ok: boolean; metrics?: Metrics; problems: string[]; error?: string }

/** Shows generated Three.js code running. The code runs in an iframe with sandbox="allow-scripts" and no
 *  allow-same-origin: it has no cookies, no storage and no access to this page, and the server sends a CSP
 *  for the frame that forbids network use. If it does not answer in a few seconds, the frame is thrown away. */
export default function CodeSandbox({ code, onResult }: { code: string; onResult?: (r: SandboxResult) => void }) {
  const frame = useRef<HTMLIFrameElement>(null);
  const [status, setStatus] = useState<"loading" | "ok" | "problem" | "timeout">("loading");
  const [detail, setDetail] = useState<SandboxResult | null>(null);
  const [generation, setGeneration] = useState(0); // a new key makes a fresh frame after a timeout

  useEffect(() => {
    setStatus("loading");
    let timer = 0;
    let sent = false;
    const send = () => {
      if (sent || !frame.current?.contentWindow) return;
      sent = true;
      frame.current.contentWindow.postMessage({ type: "run", code }, "*"); // the frame has no origin to name
      timer = window.setTimeout(() => { setStatus("timeout"); setGeneration((g) => g + 1); }, 6000);
    };
    const onMessage = (ev: MessageEvent) => {
      if (ev.source !== frame.current?.contentWindow) return; // only our own frame
      const d = ev.data as { type?: string } & SandboxResult;
      if (d?.type === "ready") send();
      if (d?.type === "result") {
        window.clearTimeout(timer);
        const r = { ok: d.ok, metrics: d.metrics, problems: d.problems ?? [], error: d.error };
        setDetail(r);
        setStatus(r.ok ? "ok" : "problem");
        onResult?.(r);
      }
    };
    window.addEventListener("message", onMessage);
    const t = window.setTimeout(send, 800); // in case "ready" was missed
    return () => { window.removeEventListener("message", onMessage); window.clearTimeout(t); window.clearTimeout(timer); };
  }, [code, generation]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="sandbox">
      <iframe key={generation} ref={frame} title="Code preview" src="/sandbox/frame.html" sandbox="allow-scripts" />
      <p className={`small ${status === "ok" ? "ok" : status === "loading" ? "muted" : "error"}`} role="status">
        {status === "loading" && "Running…"}
        {status === "timeout" && "The preview took too long and was stopped."}
        {status === "ok" && detail?.metrics && `${detail.metrics.meshes} meshes, ${detail.metrics.triangles.toLocaleString()} triangles, ${detail.metrics.size.map((v) => v.toFixed(2)).join(" × ")} units`}
        {status === "problem" && (detail?.error ?? detail?.problems.join(" "))}
      </p>
    </div>
  );
}
