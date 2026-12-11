import { useCallback, useEffect, useState } from "react";
import AuthScreen from "./AuthScreen.jsx";
import AdminAssistant from "./AdminAssistant.jsx";
import AdminDashboard from "./AdminDashboard.jsx";
import AuditAdmin from "./AuditAdmin.jsx";
import NotificationsAdmin from "./NotificationsAdmin.jsx";
import OrdersAdmin from "./OrdersAdmin.jsx";
import ReportAdmin from "./ReportAdmin.jsx";
import StockAdmin from "./StockAdmin.jsx";
import UserPortal from "./UserPortal.jsx";
import { getApiError } from "./apiError.js";

export default function App() {
  const [identity, setIdentity] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState("");
  const [tab, setTab] = useState("dashboard");
  const [users, setUsers] = useState([]);
  const [err, setErr] = useState("");

  const api = useCallback(async (path, opts = {}) => {
    const r = await fetch("/api" + path, {
      ...opts,
      credentials: "include",
      headers: { ...(opts.headers || {}) },
    });
    if (!r.ok) {
      if (r.status === 401) throw new Error("Session expired. Please login again.");
      throw new Error(await getApiError(r, "Request failed"));
    }
    return r.json();
  }, []);

  useEffect(() => {
    fetch("/api/auth/me", { credentials: "include" })
      .then(async (response) => {
        if (response.status === 401) {
          setIdentity(null);
          return;
        }
        if (!response.ok) throw new Error(await getApiError(response, "Unable to check your login."));
        setIdentity(await response.json());
      })
      .catch((requestError) => setAuthError(requestError.message))
      .finally(() => setAuthLoading(false));
  }, []);

  const load = useCallback(() => {
    if (!identity || identity.role !== "admin") return;
    setErr("");
    if (tab === "users") api("/admin/users").then(setUsers).catch(() => setUsers([]));
  }, [api, identity, tab]);
  useEffect(load, [load]);

  const logout = async () => {
    await fetch("/api/auth/logout", { method: "POST", credentials: "include" });
    setIdentity(null);
  };
  const setUserActive = async (id, active) => {
    try {
      const updated = await api(`/admin/users/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active }),
      });
      setUsers((current) => current.map((user) => user.id === updated.id ? updated : user));
    } catch (requestError) {
      setErr(requestError.message);
    }
  };
  if (authLoading) return <main className="auth-loading">Checking login…</main>;
  if (!identity) return (
    <>
      {authError && <p className="auth-global-error" role="alert">{authError}</p>}
      <AuthScreen onAuthenticated={setIdentity} />
    </>
  );
  if (identity.role === "user") return <UserPortal identity={identity} onLogout={logout} />;

  return (<>
    <header><h1>psAIAssistant</h1>
      <div className="header-user"><span>{identity.username}</span>
        <button type="button" className="header-button" onClick={logout}>Logout</button></div></header>
    <main>
      {err && <p role="alert">{err}</p>}
      <nav>{["dashboard", "stock", "orders", "reports", "ai", "audit", "notifications", "users"].map((t) =>
        <button key={t} className={t === tab ? "" : "off"} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>)}</nav>
      {tab === "dashboard" ? <AdminDashboard api={api} /> : tab === "stock" ? <StockAdmin api={api} /> : tab === "orders" ? <OrdersAdmin api={api} /> : tab === "reports" ? <ReportAdmin api={api} /> : tab === "ai" ? <AdminAssistant api={api} /> : tab === "audit" ? <AuditAdmin api={api} /> : tab === "notifications" ? <NotificationsAdmin api={api} /> : tab === "users" ? <div className="table">
        <table><thead><tr><th>Username</th><th>Name</th><th>Email</th><th>WhatsApp</th><th>Created</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>{users.map((user) => <tr key={user.id}>
            <td>{user.username}</td><td>{user.display_name || "–"}</td>
            <td>{user.email || "–"}</td><td>{user.phone || "–"}</td>
            <td>{new Date(user.created_at).toLocaleString()}</td>
            <td>{user.active ? "Active" : "Disabled"}</td>
            <td><button type="button" className="off"
              onClick={() => setUserActive(user.id, !user.active)}>
              {user.active ? "Disable" : "Enable"}
            </button></td>
          </tr>)}</tbody></table>
        {!users.length && <p style={{ padding: 12 }}>No user accounts have been created yet.</p>}
      </div> : null}
    </main></>);
}
