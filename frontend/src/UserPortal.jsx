import { useEffect, useMemo, useState } from "react";
import { getApiError } from "./apiError.js";

function formatMoney(value) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(value || 0);
}

async function readResponse(response, fallback) {
  if (!response.ok) {
    throw new Error(await getApiError(response, fallback));
  }
  return response.json();
}

function BrandSalesPie({ data }) {
  const total = data.reduce((sum, row) => sum + row.revenue, 0);
  const colors = ["#1f6f4a", "#e59a1a", "#4d7c8a", "#6d5a8d", "#b53b30", "#59645c"];
  let cursor = 0;
  const segments = data.map((row, index) => {
    const start = cursor;
    const end = cursor + (total ? row.revenue * 100 / total : 0);
    cursor = end;
    return `${colors[index % colors.length]} ${start}% ${end}%`;
  });
  return (
    <div className="user-sales-layout">
      <div className="user-sales-pie" style={{
        background: total ? `conic-gradient(${segments.join(",")})` : "#edf0ed",
      }}><span>{formatMoney(total)}<small>your sales</small></span></div>
      <div className="user-sales-legend">
        {data.map((row, index) => (
          <span key={row.brand}>
            <i style={{ background: colors[index % colors.length] }} />
            {row.brand}: <b>{row.units} units</b>
          </span>
        ))}
        {data.length === 0 && <p>No completed purchases yet.</p>}
      </div>
    </div>
  );
}

export default function UserPortal({ identity, onLogout }) {
  const [items, setItems] = useState([]);
  const [orders, setOrders] = useState([]);
  const [salesAnalytics, setSalesAnalytics] = useState(null);
  const [brands, setBrands] = useState([]);
  const [categories, setCategories] = useState([]);
  const [cart, setCart] = useState({});
  const [quantities, setQuantities] = useState({});
  const [brand, setBrand] = useState("");
  const [category, setCategory] = useState("");
  const [search, setSearch] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(true);
  const [placing, setPlacing] = useState(false);
  const [assistantMessages, setAssistantMessages] = useState([]);
  const [assistantInput, setAssistantInput] = useState("");
  const [assistantSending, setAssistantSending] = useState(false);

  const load = async () => {
    const query = new URLSearchParams();
    if (brand) query.set("brand", brand);
    if (category) query.set("category", category);
    if (search.trim()) query.set("search", search.trim());
    const [stockResponse, ordersResponse, analyticsResponse, assistantResponse, brandsResponse, categoriesResponse] = await Promise.all([
      fetch(`/api/stock${query.size ? `?${query}` : ""}`, { credentials: "include" }),
      fetch("/api/orders", { credentials: "include" }),
      fetch("/api/orders/analytics", { credentials: "include" }),
      fetch("/api/assistant/conversation", { credentials: "include" }),
      fetch("/api/stock/brands", { credentials: "include" }),
      fetch("/api/stock/categories", { credentials: "include" }),
    ]);
    setItems(await readResponse(stockResponse, "Unable to load stock."));
    setOrders(await readResponse(ordersResponse, "Unable to load orders."));
    setSalesAnalytics(await readResponse(analyticsResponse, "Unable to load sales."));
    const assistant = await readResponse(assistantResponse, "Unable to load the assistant.");
    setAssistantMessages(assistant.messages);
    setBrands(await readResponse(brandsResponse, "Unable to load brands."));
    setCategories(await readResponse(categoriesResponse, "Unable to load categories."));
  };

  useEffect(() => {
    load()
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      load().catch((requestError) => setError(requestError.message));
    }, 250);
    return () => clearTimeout(timer);
  }, [brand, category, search]);

  const cartItems = useMemo(
    () => items.filter((item) => cart[item.id]).map((item) => ({
      ...item,
      quantity: cart[item.id],
    })),
    [items, cart],
  );

  const cartTotal = cartItems.reduce(
    (total, item) => total + item.selling_price * item.quantity,
    0,
  );

  const setQuantity = (item, value) => {
    const quantity = Math.max(1, Math.min(item.available, Number(value) || 1));
    setQuantities((current) => ({ ...current, [item.id]: quantity }));
  };

  const updateCartQuantity = (item, value) => {
    const quantity = Math.max(1, Math.min(item.available, Number(value) || 1));
    setCart((current) => ({ ...current, [item.id]: quantity }));
  };

  const addToCart = (item) => {
    const quantity = quantities[item.id] || 1;
    setCart((current) => ({
      ...current,
      [item.id]: Math.min(item.available, (current[item.id] || 0) + quantity),
    }));
    setNotice(`${item.name} added to cart.`);
  };

  const placeOrder = async (orderItems) => {
    if (!orderItems.length) return;
    setPlacing(true);
    setError("");
    setNotice("");
    try {
      const response = await fetch("/api/orders", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({
          items: orderItems.map((item) => ({
            stock_item_id: item.id,
            quantity: item.quantity,
          })),
          note,
        }),
      });
      const order = await readResponse(response, "Unable to place the order.");
      setOrders((current) => [order, ...current]);
      setCart({});
      setNote("");
      setNotice(`Order #${order.id} placed. Stock is reserved for your order.`);
      await load();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setPlacing(false);
    }
  };

  const sendAssistantText = async (text) => {
    const question = text.trim();
    if (!question) return;
    setAssistantSending(true);
    setError("");
    try {
      const response = await fetch("/api/assistant/messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        credentials: "include",
        body: JSON.stringify({ text: question }),
      });
      const data = await readResponse(response, "Unable to contact the assistant.");
      setAssistantMessages((current) => [
        ...current,
        { id: `user-${Date.now()}`, role: "user", text: question, created_at: new Date().toISOString() },
        data.message,
      ]);
      setAssistantInput("");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setAssistantSending(false);
    }
  };

  const sendAssistant = async (event) => {
    event.preventDefault();
    await sendAssistantText(assistantInput);
  };

  return (
    <>
      <header>
        <h1>psAIAssistant</h1>
        <div className="header-user">
          <span>{identity.display_name || identity.username}</span>
          <button type="button" className="header-button" onClick={onLogout}>Logout</button>
        </div>
      </header>
      <main>
        <section className="user-welcome">
          <h2>Welcome, {identity.display_name || identity.username}</h2>
          <p>Browse wholesale stock, add multiple items to your cart, or place a quick order.</p>
        </section>
        {error && <p className="catalog-error" role="alert">{error}</p>}
        {notice && <p className="catalog-notice" role="status">{notice}</p>}

        <section className="customer-stock">
          <div className="customer-stock-heading">
            <div><h2>Wholesale stock</h2><p>Prices shown are wholesale prices.</p></div>
            <div className="customer-stock-filters">
              <label>Search<input value={search} placeholder="SKU or item" onChange={(event) => setSearch(event.target.value)} /></label>
              <label>Brand<select value={brand} onChange={(event) => setBrand(event.target.value)}>
                <option value="">All brands</option>
                {brands.map((option) => <option key={option.id}>{option.name}</option>)}
              </select></label>
              <label>Category<select value={category} onChange={(event) => setCategory(event.target.value)}>
                <option value="">All categories</option>
                {categories.map((option) => <option key={option.id}>{option.name}</option>)}
              </select></label>
            </div>
          </div>
          {loading && <p>Loading stock…</p>}
          {!loading && items.length === 0 && <p>No stock matches these filters.</p>}
          <div className="customer-stock-grid">
            {items.map((item) => (
              <article className="customer-stock-card" key={item.id}>
                <div className="customer-stock-meta">
                  <span>{item.brand}</span>
                  <span>{item.category}</span>
                </div>
                <h3>{item.name}</h3>
                <p>{item.sku} · {item.available} {item.unit} available</p>
                <b>{formatMoney(item.selling_price)}</b>
                <div className="customer-stock-actions">
                  <label>
                    Qty
                    <input type="number" min="1" max={item.available} value={quantities[item.id] || 1}
                      onChange={(event) => setQuantity(item, event.target.value)} />
                  </label>
                  <button type="button" className="stock-secondary" onClick={() => addToCart(item)}>Add to cart</button>
                  <button type="button" disabled={placing}
                    onClick={() => placeOrder([{ ...item, quantity: quantities[item.id] || 1 }])}>Order now</button>
                </div>
              </article>
            ))}
          </div>
        </section>

        <section className="user-sales">
          <div className="user-sales-heading">
            <div><h2>Your brand-wise purchases</h2><p>Sales from your confirmed, packed, and delivered orders only.</p></div>
            <b>{salesAnalytics?.summary?.units ?? 0} units</b>
          </div>
          <BrandSalesPie data={salesAnalytics?.brand_sales || []} />
        </section>

        <section className="customer-cart">
          <div className="customer-cart-heading"><h2>Your cart</h2><b>{formatMoney(cartTotal)}</b></div>
          {cartItems.length === 0 && <p>Your cart is empty.</p>}
          {cartItems.map((item) => (
            <article key={item.id}>
              <div><strong>{item.sku} · {item.name}</strong><span>{item.brand}</span></div>
              <label>Qty<input type="number" min="1" max={item.available} value={item.quantity}
                onChange={(event) => updateCartQuantity(item, event.target.value)} /></label>
              <b>{formatMoney(item.selling_price * item.quantity)}</b>
              <button type="button" className="stock-secondary"
                onClick={() => setCart((current) => {
                  const next = { ...current };
                  delete next[item.id];
                  return next;
                })}>Remove</button>
            </article>
          ))}
          {cartItems.length > 0 && (
            <div className="customer-cart-footer">
              <label>Order note<textarea rows="2" value={note} maxLength="1000"
                onChange={(event) => setNote(event.target.value)} /></label>
              <button type="button" disabled={placing} onClick={() => placeOrder(cartItems)}>
                {placing ? "Placing…" : `Place order · ${formatMoney(cartTotal)}`}
              </button>
            </div>
          )}
        </section>

        <section className="customer-orders">
          <h2>Your orders</h2>
          {orders.length === 0 && <p>No orders yet.</p>}
          {orders.map((order) => (
            <article key={order.id}>
              <div className="customer-order-heading">
                <strong>Order #{order.id}</strong>
                <span className={`order-status order-status-${order.status}`}>{order.status}</span>
              </div>
              {order.items.map((item) => (
                <p key={item.id}>{item.quantity} × {item.name} ({item.sku}) · {formatMoney(item.line_total)}</p>
              ))}
              <b>Total {formatMoney(order.total)}</b>
            </article>
          ))}
        </section>

        <section className="assistant-user">
          <div className="assistant-user-heading">
            <div><h2>Assistant</h2><p>Ask about products, prices, stock, or details from uploaded PDFs.</p></div>
          </div>
          <div className="customer-assistant-suggestions">
            {[
              "Which items are available?",
              "What is my latest order status?",
              "Suggest a similar item with stock.",
            ].map((suggestion) => (
              <button type="button" className="stock-secondary" key={suggestion}
                disabled={assistantSending} onClick={() => sendAssistantText(suggestion)}>{suggestion}</button>
            ))}
          </div>
          <div className="assistant-messages" aria-live="polite">
            {assistantMessages.length === 0 && <p>Start by asking a product or service question.</p>}
            {assistantMessages.map((message) => (
              <article className={`assistant-message ${message.role}`} key={message.id}>
                <strong>{message.role === "user" ? "You" : message.role === "agent" ? "Staff" : "Assistant"}</strong>
                <p>{message.text}</p>
              </article>
            ))}
          </div>
          <form className="assistant-user-form" onSubmit={sendAssistant}>
            <input value={assistantInput} maxLength="2000"
              placeholder="Ask about a product or service"
              onChange={(event) => setAssistantInput(event.target.value)} />
            <button type="submit" disabled={assistantSending || !assistantInput.trim()}>
              {assistantSending ? "Sending…" : "Send"}
            </button>
          </form>
        </section>
      </main>
    </>
  );
}
