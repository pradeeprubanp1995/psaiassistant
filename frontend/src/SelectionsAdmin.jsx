import { useCallback, useEffect, useState } from "react";

export default function SelectionsAdmin({ api }) {
  const [items, setItems] = useState([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    api("/admin/catalog/selections")
      .then(setItems)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [api]);

  useEffect(load, [load]);

  const updateStatus = async (id, status) => {
    try {
      const updated = await api(`/admin/catalog/selections/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      setItems((current) => current.map((item) => item.id === id ? updated : item));
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  return (
    <section className="selections-admin">
      {error && <p className="catalog-error" role="alert">{error}</p>}
      {loading && <p>Loading selections…</p>}
      {!loading && items.length === 0 && <p>No user selections yet.</p>}
      {!loading && items.length > 0 && (
        <div className="table">
          <table>
            <thead><tr><th>User</th><th>Choice</th><th>Details</th><th>Note</th><th>Status</th></tr></thead>
            <tbody>{items.map((selection) => (
              <tr key={selection.id}>
                <td>{selection.user.display_name || selection.user.username}</td>
                <td><strong>{selection.item.name}</strong><br />{selection.item.kind}</td>
                <td>{selection.item.price == null ? "Price not listed" : `₹${selection.item.price}`}
                  {selection.item.kind === "product" && (
                    <><br />Stock: {selection.item.stock_quantity ?? "Not listed"} {selection.item.stock_unit}</>
                  )}
                </td>
                <td>{selection.note || "–"}</td>
                <td>
                  <select value={selection.status}
                    onChange={(event) => updateStatus(selection.id, event.target.value)}>
                    <option value="new">New</option>
                    <option value="contacted">Contacted</option>
                    <option value="closed">Closed</option>
                  </select>
                </td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      )}
    </section>
  );
}
