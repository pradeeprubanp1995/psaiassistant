import { useCallback, useEffect, useState } from "react";

const STATUS_OPTIONS = ["pending", "confirmed", "rejected", "packed", "delivered", "cancelled"];
const ALLOWED_NEXT = {
  pending: ["confirmed", "rejected", "cancelled"],
  confirmed: ["packed", "cancelled"],
  packed: ["delivered", "cancelled"],
  rejected: [],
  delivered: [],
  cancelled: [],
};

function formatMoney(value) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(value || 0);
}

export default function OrdersAdmin({ api }) {
  const [orders, setOrders] = useState([]);
  const [stockItems, setStockItems] = useState([]);
  const [status, setStatus] = useState("");
  const [confirmations, setConfirmations] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api(`/admin/orders${status ? `?status=${status}` : ""}`)
      .then(setOrders)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
    api("/admin/stock?active=true")
      .then(setStockItems)
      .catch((requestError) => setError(requestError.message));
  }, [api, status]);

  useEffect(load, [load]);

  const confirmation = (order) => confirmations[order.id] || {
    profit_mode: "",
    profit_value: "",
    free_items: [],
  };

  const setConfirmation = (order, changes) => {
    setConfirmations((current) => ({
      ...current,
      [order.id]: { ...confirmation(order), ...changes },
    }));
  };

  const updateStatus = async (order, nextStatus) => {
    setError("");
    setNotice("");
    try {
      const draft = confirmation(order);
      const payload = { status: nextStatus };
      if (nextStatus === "confirmed") {
        payload.profit_mode = draft.profit_mode || null;
        payload.profit_value = draft.profit_value === "" ? null : Number(draft.profit_value);
        payload.free_items = draft.free_items;
      }
      const updated = await api(`/admin/orders/${order.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setOrders((current) => current.map((item) => item.id === updated.id ? updated : item));
      setNotice(`Order #${order.id} moved to ${nextStatus}.`);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const addFreeItem = (order, stockItemId) => {
    if (!stockItemId) return;
    const existing = confirmation(order).free_items;
    if (existing.some((item) => item.stock_item_id === Number(stockItemId))) return;
    setConfirmation(order, {
      free_items: [
        ...existing,
        { stock_item_id: Number(stockItemId), quantity: 1 },
      ],
    });
  };

  const updateFreeQuantity = (order, stockItemId, quantity) => {
    setConfirmation(order, {
      free_items: confirmation(order).free_items.map((item) =>
        item.stock_item_id === stockItemId
          ? { ...item, quantity: Math.max(1, Number(quantity) || 1) }
          : item
      ),
    });
  };

  const removeFreeItem = (order, stockItemId) => {
    setConfirmation(order, {
      free_items: confirmation(order).free_items.filter(
        (item) => item.stock_item_id !== stockItemId,
      ),
    });
  };

  const printBill = (order) => {
    const bill = document.getElementById(`order-bill-${order.id}`);
    if (!bill) return;
    document.body.classList.add("printing-bill");
    bill.classList.add("print-visible");
    window.print();
    bill.classList.remove("print-visible");
    document.body.classList.remove("printing-bill");
  };

  return (
    <section className="orders-admin">
      <div className="orders-heading">
        <div>
          <h2>Customer orders</h2>
          <p>Confirm orders to deduct stock and move them through fulfilment.</p>
        </div>
        <label>
          Status
          <select value={status} onChange={(event) => setStatus(event.target.value)}>
            <option value="">All statuses</option>
            {STATUS_OPTIONS.map((option) => <option key={option}>{option}</option>)}
          </select>
        </label>
      </div>
      {error && <p className="orders-error" role="alert">{error}</p>}
      {notice && <p className="orders-notice" role="status">{notice}</p>}
      {loading && <p>Loading orders…</p>}
      {!loading && orders.length === 0 && <p>No orders match this status.</p>}
      {!loading && orders.map((order) => (
        <article className="order-card" key={order.id}>
          <div className="order-card-header">
            <div>
              <strong>Order #{order.id}</strong>
              <span>{order.user.display_name || order.user.username}</span>
              <small>{new Date(order.created_at).toLocaleString()}</small>
            </div>
            <span className={`order-status order-status-${order.status}`}>{order.status}</span>
          </div>
          <div className="order-items">
            {order.items.map((item) => (
              <div key={item.id}>
                <strong>{item.sku} · {item.name}</strong>
                <span>{item.brand} / {item.category}</span>
                <span>{item.quantity} {item.unit} × {formatMoney(item.unit_price)}</span>
                <b>{formatMoney(item.line_total)}</b>
              </div>
            ))}
          </div>
          {order.free_items?.length > 0 && (
            <div className="order-free-items">
              <strong>Free items</strong>
              {order.free_items.map((item) => (
                <span key={item.id}>{item.quantity} × {item.name} ({item.sku})</span>
              ))}
            </div>
          )}
          {order.status === "pending" && (
            <div className="order-confirmation">
              <h3>Confirm order</h3>
              <div>
                <label>Profit option
                  <select value={confirmation(order).profit_mode}
                    onChange={(event) => setConfirmation(order, { profit_mode: event.target.value })}>
                    <option value="">Use existing selling price</option>
                    <option value="amount">Profit amount (₹)</option>
                    <option value="percent">Profit percent (%)</option>
                  </select>
                </label>
                {confirmation(order).profit_mode && (
                  <label>{confirmation(order).profit_mode === "percent" ? "Profit %" : "Profit amount"}
                    <input type="number" min="0" step="0.01" value={confirmation(order).profit_value}
                      onChange={(event) => setConfirmation(order, { profit_value: event.target.value })} />
                  </label>
                )}
                <label>Add free item
                  <select defaultValue="" onChange={(event) => addFreeItem(order, event.target.value)}>
                    <option value="">Select stock item</option>
                    {stockItems.map((item) => (
                      <option key={item.id} value={item.id}>{item.sku} · {item.name} ({item.available} available)</option>
                    ))}
                  </select>
                </label>
              </div>
              {confirmation(order).profit_mode && (
                <p className="order-confirmation-help">Final selling price is calculated from item cost and cannot be below cost.</p>
              )}
              {confirmation(order).free_items.map((freeItem) => {
                const item = stockItems.find((entry) => entry.id === freeItem.stock_item_id);
                return (
                  <div className="order-free-editor" key={freeItem.stock_item_id}>
                    <span>{item?.sku} · {item?.name}</span>
                    <label>Free qty<input type="number" min="1" max={item?.available || 1}
                      value={freeItem.quantity}
                      onChange={(event) => updateFreeQuantity(order, freeItem.stock_item_id, event.target.value)} /></label>
                    <button type="button" className="stock-secondary"
                      onClick={() => removeFreeItem(order, freeItem.stock_item_id)}>Remove</button>
                  </div>
                );
              })}
            </div>
          )}
          {order.note && <p className="order-note"><strong>Customer note:</strong> {order.note}</p>}
          <div className="order-card-footer">
            <b>Total: {formatMoney(order.total)}</b>
            <label>
              Update status
              <select value={order.status}
                onChange={(event) => updateStatus(order, event.target.value)}>
                <option value={order.status}>{order.status}</option>
                {ALLOWED_NEXT[order.status].map((option) => <option key={option}>{option}</option>)}
              </select>
            </label>
            {order.status !== "pending" && (
              <button type="button" onClick={() => printBill(order)}>Print bill</button>
            )}
          </div>
          <div id={`order-bill-${order.id}`} className="order-bill">
            <h2>Sales Bill</h2>
            <p><strong>Order #{order.id}</strong> · {new Date(order.created_at).toLocaleString()}</p>
            <p><strong>Customer:</strong> {order.user.display_name || order.user.username}</p>
            <table><thead><tr><th>Item</th><th>Qty</th><th>Rate</th><th>Amount</th></tr></thead>
              <tbody>{order.items.map((item) => (
                <tr key={item.id}><td>{item.sku} · {item.name}</td><td>{item.quantity}</td><td>{formatMoney(item.unit_price)}</td><td>{formatMoney(item.line_total)}</td></tr>
              ))}</tbody>
            </table>
            {order.free_items?.length > 0 && (
              <p><strong>Free items:</strong> {order.free_items.map((item) => `${item.quantity} × ${item.name}`).join(", ")}</p>
            )}
            <div className="order-bill-totals">
              <span>Subtotal: {formatMoney(order.subtotal)}</span>
              {order.profit_amount > 0 && <span>Profit ({order.profit_mode === "percent" ? `${order.profit_value}%` : "amount"}): {formatMoney(order.profit_amount)}</span>}
              <strong>Total: {formatMoney(order.total)}</strong>
            </div>
          </div>
        </article>
      ))}
    </section>
  );
}
