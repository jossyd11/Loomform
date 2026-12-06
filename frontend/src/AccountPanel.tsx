import { useCallback, useEffect, useState } from "react";
import { api, type TokenRow } from "./api";
import { useAction } from "./Common";

export default function AccountPanel() {
  const [tokens, setTokens] = useState<TokenRow[]>([]);
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState<string | null>(null);
  const { busy, error, run } = useAction();
  const load = useCallback(() => { api.tokens().then(setTokens).catch(() => undefined); }, []);
  useEffect(load, [load]);
  return (
    <div className="admin panel">
      <h2>Access tokens</h2>
      <p className="muted small">A token lets the command line or an AI agent (through MCP) use your account with the same limits. Anyone who has a token can spend your budget, so keep it private. It is shown once.</p>
      <form onSubmit={(e) => { e.preventDefault(); run(async () => { setFresh((await api.createToken(name.trim() || "token")).token); setName(""); load(); }); }}>
        <label>Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="Kiro on my laptop" maxLength={80} /></label>
        <button disabled={busy}>Create token (valid 90 days)</button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      {fresh && (
        <div className="notice">
          <p>Copy it now: <code>{fresh}</code></p>
          <p className="small">Use it like this:</p>
          <pre className="small">{`export LOOMFORM_URL=${window.location.origin}\nexport LOOMFORM_TOKEN=${fresh}\npython -m loomform.client whoami\npython -m loomform.mcp_server   # for an AI agent`}</pre>
        </div>
      )}
      <ul className="plain">
        {tokens.map((t) => (
          <li key={t.id}>{t.name} <code>{t.prefix}…</code> {t.revoked ? "(revoked)" : t.last_used_at ? `used ${new Date(t.last_used_at).toLocaleDateString()}` : "never used"}
            {!t.revoked && <button className="link" onClick={() => run(async () => { await api.revokeToken(t.id); load(); })}>revoke</button>}
          </li>
        ))}
        {tokens.length === 0 && <li className="muted">No tokens yet.</li>}
      </ul>
    </div>
  );
}
