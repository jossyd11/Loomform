import { useCallback, useEffect, useState } from "react";
import { ApiError, api, type Me } from "./api";
import AdminPanel from "./AdminPanel";
import AccountPanel from "./AccountPanel";
import AuthForm from "./AuthForm";
import Studio from "./Studio";

export default function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"studio" | "account" | "admin">("studio");

  const refreshMe = useCallback(() => {
    api.me().then(setMe).catch((e) => { if (e instanceof ApiError && e.status === 401) setMe(null); });
  }, []);

  useEffect(() => {
    api.me().then(setMe).catch(() => setMe(null)).finally(() => setLoading(false));
  }, []);

  if (loading) return <p className="muted center">Loading…</p>;
  if (!me) return <AuthForm onDone={setMe} />;

  return (
    <>
      <header>
        <strong>Loomform</strong>
        <nav>
          <button className={tab === "studio" ? "active" : ""} onClick={() => setTab("studio")}>Studio</button>
          <button className={tab === "account" ? "active" : ""} onClick={() => setTab("account")}>Tokens</button>
          {me.is_admin && <button className={tab === "admin" ? "active" : ""} onClick={() => setTab("admin")}>Admin</button>}
        </nav>
        <span className="muted">{me.email}</span>
        <button onClick={async () => { await api.logout(); setMe(null); }}>Sign out</button>
      </header>
      {tab === "studio" ? <Studio me={me} refreshMe={refreshMe} /> : tab === "account" ? <AccountPanel /> : <AdminPanel />}
    </>
  );
}
