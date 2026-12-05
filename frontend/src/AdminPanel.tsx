import { useCallback, useEffect, useState } from "react";
import { api, type AdminUser, type InviteRow } from "./api";

export default function AdminPanel() {
  const [stop, setStop] = useState<{ stopped: boolean; forced_by_environment: boolean } | null>(null);
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [invites, setInvites] = useState<InviteRow[]>([]);
  const [email, setEmail] = useState("");
  const [newCode, setNewCode] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, u, i] = await Promise.all([api.admin.gpuStop(), api.admin.users(), api.admin.invites()]);
      setStop(s); setUsers(u); setInvites(i);
    } catch (e) { setError(e instanceof Error ? e.message : "Failed to load."); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const wrap = (fn: () => Promise<unknown>) => async () => {
    setError(null);
    try { await fn(); await load(); } catch (e) { setError(e instanceof Error ? e.message : "Failed."); }
  };

  return (
    <div className="admin panel">
      <h2>Admin</h2>
      {error && <p className="error" role="alert">{error}</p>}

      <div className={`stopbox ${stop?.stopped ? "on" : ""}`}>
        <strong>GPU stop switch: {stop?.stopped ? "STOPPED" : "running"}</strong>
        {stop?.forced_by_environment && <span> (forced by server setting; cannot be turned off here)</span>}
        <button className={stop?.stopped ? "" : "danger"} disabled={!stop || stop.forced_by_environment}
          onClick={wrap(() => api.admin.setGpuStop(!stop!.stopped))}>
          {stop?.stopped ? "Resume generation" : "Stop all generation"}
        </button>
      </div>

      <h3>Invites</h3>
      <form onSubmit={(e) => { e.preventDefault(); wrap(async () => { setNewCode((await api.admin.createInvite(email.trim() || null, 7)).code); setEmail(""); })(); }}>
        <label>Lock to an email (optional)<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        <button>Create invite (valid 7 days)</button>
      </form>
      {newCode && <p className="notice">Copy this code now. It is shown once: <code>{newCode}</code></p>}
      <ul className="plain">
        {invites.map((i) => (
          <li key={i.id}>{i.email ?? "any email"} · {i.used ? "used" : i.revoked ? "revoked" : `expires ${new Date(i.expires_at).toLocaleDateString()}`}
            {!i.used && !i.revoked && <button className="link" onClick={wrap(() => api.admin.revokeInvite(i.id))}>revoke</button>}
          </li>
        ))}
      </ul>

      <h3>Users</h3>
      <ul className="plain">
        {users.map((u) => (
          <li key={u.id}>{u.email}{u.is_admin ? " (admin)" : ""} · {u.usage.jobs_today} jobs today · {u.is_active ? "active" : "disabled"}
          </li>
        ))}
      </ul>
    </div>
  );
}
