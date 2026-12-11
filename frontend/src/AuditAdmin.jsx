import { useCallback, useEffect, useState } from "react";

const ACTIONS = [
  "",
  "login",
  "login_failed",
  "login_denied",
  "register",
  "user_status_updated",
  "stock_created",
  "stock_updated",
  "stock_imported",
  "brand_created",
  "brand_updated",
  "category_created",
  "category_updated",
  "order_created",
  "order_status_updated",
  "assistant_query",
];

function formatDetails(details) {
  return Object.entries(details || {}).map(([key, value]) => `${key}: ${JSON.stringify(value)}`).join(" · ");
}

export default function AuditAdmin({ api }) {
  const [entries, setEntries] = useState([]);
  const [action, setAction] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api(`/admin/audit${action ? `?action=${action}` : ""}`)
      .then(setEntries)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [api, action]);

  useEffect(load, [load]);

  return (
    <section className="audit-admin">
      <div className="audit-heading">
        <div><h2>Security audit trail</h2><p>Immutable records for authentication and ERP changes.</p></div>
        <label>Action<select value={action} onChange={(event) => setAction(event.target.value)}>
          {ACTIONS.map((option) => <option key={option} value={option}>{option || "All actions"}</option>)}
        </select></label>
      </div>
      {error && <p className="audit-error" role="alert">{error}</p>}
      {loading && <p>Loading audit trail…</p>}
      {!loading && entries.length === 0 && <p>No audit events match this filter.</p>}
      {!loading && entries.length > 0 && (
        <div className="audit-table">
          <table>
            <thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th><th>IP</th></tr></thead>
            <tbody>{entries.map((entry) => (
              <tr key={entry.id}>
                <td>{new Date(entry.created_at).toLocaleString()}</td>
                <td><strong>{entry.actor_username || "Anonymous"}</strong><span>{entry.actor_role}</span></td>
                <td><code>{entry.action}</code></td>
                <td>{entry.entity_type}{entry.entity_id ? ` #${entry.entity_id}` : ""}</td>
                <td>{formatDetails(entry.details) || "–"}</td>
                <td>{entry.ip_address || "–"}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
