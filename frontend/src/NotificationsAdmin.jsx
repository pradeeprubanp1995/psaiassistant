import { useCallback, useEffect, useState } from "react";

const STATUS_OPTIONS = ["", "pending", "sent", "failed"];

export default function NotificationsAdmin({ api }) {
  const [items, setItems] = useState([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api(`/admin/notifications${status ? `?status=${status}` : ""}`)
      .then(setItems)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [api, status]);

  useEffect(load, [load]);

  const retry = async (item) => {
    setError("");
    setNotice("");
    try {
      const updated = await api(`/admin/notifications/${item.id}/retry`, { method: "POST" });
      setItems((current) => current.map((entry) => entry.id === updated.id ? updated : entry));
      setNotice(`Notification #${item.id} queued again.`);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  return (
    <section className="notifications-admin">
      <div className="notifications-heading">
        <div><h2>Notifications</h2><p>WhatsApp and email delivery status for orders and stock alerts.</p></div>
        <label>Status<select value={status} onChange={(event) => setStatus(event.target.value)}>
          {STATUS_OPTIONS.map((option) => <option key={option} value={option}>{option || "All statuses"}</option>)}
        </select></label>
      </div>
      {error && <p className="notifications-error" role="alert">{error}</p>}
      {notice && <p className="notifications-notice" role="status">{notice}</p>}
      {loading && <p>Loading notifications…</p>}
      {!loading && items.length === 0 && <p>No notifications match this filter.</p>}
      {!loading && items.length > 0 && (
        <div className="notifications-table">
          <table>
            <thead><tr><th>Created</th><th>Channel</th><th>Event</th><th>Recipient</th><th>Status</th><th>Attempts</th><th>Action</th></tr></thead>
            <tbody>{items.map((item) => (
              <tr key={item.id}>
                <td>{new Date(item.created_at).toLocaleString()}</td>
                <td>{item.channel}</td><td>{item.event.replace("_", " ")}</td>
                <td>{item.recipient}</td><td><span className={`notification-status notification-${item.status}`}>{item.status}</span></td>
                <td>{item.attempts}</td>
                <td>{item.status === "failed" ? <button type="button" className="stock-secondary" onClick={() => retry(item)}>Retry</button> : "–"}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
