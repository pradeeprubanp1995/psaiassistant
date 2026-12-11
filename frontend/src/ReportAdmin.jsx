import { useCallback, useEffect, useMemo, useState } from "react";
import { getApiError } from "./apiError.js";

function formatMoney(value) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(value || 0);
}

function todayString() {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}

function monthStartString() {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-01`;
}

function LineChart({ data }) {
  const width = 720;
  const height = 220;
  const pad = 28;
  const max = Math.max(...data.map((row) => row.revenue), 1);
  const points = data.map((row, index) => {
    const x = data.length === 1 ? width / 2 : pad + index * (width - pad * 2) / (data.length - 1);
    const y = height - pad - row.revenue * (height - pad * 2) / max;
    return `${x},${y}`;
  }).join(" ");

  return (
    <div className="report-chart-scroll">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Daily sales revenue chart">
        {[0, 1, 2, 3].map((line) => {
          const y = pad + line * (height - pad * 2) / 3;
          return <line key={line} x1={pad} x2={width - pad} y1={y} y2={y} className="report-grid-line" />;
        })}
        <polyline points={points} className="report-line" />
        {data.map((row, index) => {
          const x = data.length === 1 ? width / 2 : pad + index * (width - pad * 2) / (data.length - 1);
          const y = height - pad - row.revenue * (height - pad * 2) / max;
          return <circle key={row.date} cx={x} cy={y} r="3" className="report-point"><title>{row.date}: {formatMoney(row.revenue)}</title></circle>;
        })}
      </svg>
    </div>
  );
}

function BrandChart({ data }) {
  const max = Math.max(...data.map((row) => row.revenue), 1);
  return (
    <div className="report-bars">
      {data.map((row) => (
        <div key={row.brand}>
          <span>{row.brand}</span>
          <div><i style={{ width: `${Math.max(2, row.revenue * 100 / max)}%` }} /></div>
          <b>{formatMoney(row.revenue)}</b>
        </div>
      ))}
      {data.length === 0 && <p>No sales for this period.</p>}
    </div>
  );
}

function StatusChart({ data }) {
  const total = data.reduce((sum, row) => sum + row.count, 0);
  const colors = ["#1f6f4a", "#e59a1a", "#b53b30", "#4d7c8a", "#6d5a8d", "#59645c"];
  let cursor = 0;
  const segments = data.map((row, index) => {
    const start = cursor;
    const end = cursor + (total ? row.count * 100 / total : 0);
    cursor = end;
    return `${colors[index % colors.length]} ${start}% ${end}%`;
  });
  return (
    <div className="report-donut-layout">
      <div className="report-donut" style={{
        background: total ? `conic-gradient(${segments.join(",")})` : "#edf0ed",
      }}><span>{total}<small>orders</small></span></div>
      <div className="report-legend">
        {data.map((row, index) => (
          <span key={row.status}><i style={{ background: colors[index % colors.length] }} />{row.status}: <b>{row.count}</b></span>
        ))}
      </div>
    </div>
  );
}

export default function ReportAdmin({ api }) {
  const [dateFrom, setDateFrom] = useState(monthStartString());
  const [dateTo, setDateTo] = useState(todayString());
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [orderRows, setOrderRows] = useState([]);
  const [orderFilters, setOrderFilters] = useState({
    customer: "",
    brand: "",
    category: "",
    status: "",
    min_quantity: "",
  });

  const query = useMemo(() => {
    const params = new URLSearchParams();
    params.set("date_from", dateFrom);
    params.set("date_to", dateTo);
    return params.toString();
  }, [dateFrom, dateTo]);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api(`/admin/reports?${query}`)
      .then(setReport)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [api, query]);

  useEffect(load, [load]);

  const loadOrderRows = useCallback(() => {
    const params = new URLSearchParams();
    params.set("date_from", dateFrom);
    params.set("date_to", dateTo);
    Object.entries(orderFilters).forEach(([key, value]) => {
      if (value !== "") params.set(key, value);
    });
    api(`/admin/reports/orders?${params}`)
      .then(setOrderRows)
      .catch((requestError) => setError(requestError.message));
  }, [api, dateFrom, dateTo, orderFilters]);

  useEffect(loadOrderRows, [loadOrderRows]);

  const download = async (format) => {
    setError("");
    try {
      const response = await fetch(`/api/admin/reports/export.${format}?${query}`, { credentials: "include" });
      if (!response.ok) {
        throw new Error(await getApiError(response, `Unable to download ${format.toUpperCase()} report`));
      }
      const url = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `erp-report.${format}`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const summary = report?.summary || {};
  const stockTotal = report?.stock_status?.reduce((sum, row) => sum + row.count, 0) || 0;

  return (
    <section className="reports-admin">
      <div className="reports-heading">
        <div><h2>Reports & analytics</h2><p>Review sales, stock, brands, order flow, and customer activity.</p></div>
        <div className="reports-controls">
          <label>From<input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} /></label>
          <label>To<input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} /></label>
          <button type="button" onClick={load}>Apply</button>
        </div>
      </div>
      <div className="reports-downloads">
        <span>Download report</span>
        <button type="button" className="stock-secondary" onClick={() => download("xlsx")}>Excel</button>
        <button type="button" className="stock-secondary" onClick={() => download("pdf")}>PDF</button>
        <button type="button" className="stock-secondary" onClick={() => download("csv")}>CSV</button>
      </div>
      {error && <p className="reports-error" role="alert">{error}</p>}
      {loading && <p>Loading reports…</p>}
      {!loading && report && (
        <>
          <div className="reports-kpis">
            <div><b>{formatMoney(summary.revenue)}</b><span>Revenue</span></div>
            <div><b>{summary.sales_orders ?? 0}</b><span>Sales orders</span></div>
            <div><b>{summary.sold_units ?? 0}</b><span>Units sold</span></div>
            <div><b>{formatMoney(summary.average_order_value)}</b><span>Average order</span></div>
            <div><b>{summary.customers ?? 0}</b><span>Customers</span></div>
            <div><b>{formatMoney(summary.stock_cost_value)}</b><span>Stock cost</span></div>
          </div>

          <div className="reports-grid">
            <article className="report-panel report-panel-wide">
              <h3>Daily sales trend</h3>
              <LineChart data={report.sales_trend} />
            </article>
            <article className="report-panel report-panel-wide">
              <h3>Customer order details</h3>
              <div className="report-order-filters">
                <label>Customer<input value={orderFilters.customer}
                  placeholder="Name or username"
                  onChange={(event) => setOrderFilters({ ...orderFilters, customer: event.target.value })} /></label>
                <label>Brand<input value={orderFilters.brand}
                  placeholder="Brand"
                  onChange={(event) => setOrderFilters({ ...orderFilters, brand: event.target.value })} /></label>
                <label>Category<input value={orderFilters.category}
                  placeholder="Category"
                  onChange={(event) => setOrderFilters({ ...orderFilters, category: event.target.value })} /></label>
                <label>Status<select value={orderFilters.status}
                  onChange={(event) => setOrderFilters({ ...orderFilters, status: event.target.value })}>
                  <option value="">All statuses</option>
                  {["pending", "confirmed", "rejected", "packed", "delivered", "cancelled"].map((option) => <option key={option}>{option}</option>)}
                </select></label>
                <label>Minimum quantity<input type="number" min="1" value={orderFilters.min_quantity}
                  onChange={(event) => setOrderFilters({ ...orderFilters, min_quantity: event.target.value })} /></label>
              </div>
              <div className="report-table report-order-table">
                <table>
                  <thead><tr><th>Order</th><th>Date</th><th>Customer</th><th>Product</th><th>Brand</th><th>Category</th><th>Qty</th><th>Rate</th><th>Total</th><th>Status</th></tr></thead>
                  <tbody>{orderRows.flatMap((order) => order.items.map((item, index) => (
                    <tr key={`${order.order_id}-${item.sku}-${index}`}>
                      <td>#{order.order_id}</td><td>{new Date(order.created_at).toLocaleDateString()}</td>
                      <td>{order.customer}<small>{order.username}</small></td>
                      <td>{item.name}<small>{item.sku}</small></td>
                      <td>{item.brand}</td><td>{item.category}</td><td>{item.quantity}</td>
                      <td>{formatMoney(item.unit_price)}</td><td>{formatMoney(item.line_total)}</td>
                      <td>{order.status}</td>
                    </tr>
                  )))}</tbody>
                </table>
                {orderRows.length === 0 && <p>No customer orders match these filters.</p>}
              </div>
            </article>
            <article className="report-panel">
              <h3>Brand revenue</h3>
              <BrandChart data={report.brand_sales} />
            </article>
            <article className="report-panel">
              <h3>Order status</h3>
              <StatusChart data={report.order_status} />
            </article>
            <article className="report-panel">
              <h3>Stock health</h3>
              <div className="report-stock-metrics">
                <div><b>{summary.stock_in_hand ?? 0}</b><span>In hand</span></div>
                <div><b>{summary.stock_available ?? 0}</b><span>Available</span></div>
                <div><b>{stockTotal}</b><span>SKUs tracked</span></div>
              </div>
              <div className="report-stock-bars">
                {report.stock_status.map((row) => (
                  <div key={row.status}>
                    <span>{row.status.replace("_", " ")}</span>
                    <b>{row.count}</b>
                  </div>
                ))}
              </div>
            </article>
            <article className="report-panel report-panel-wide">
              <h3>Top customer activity</h3>
              <div className="report-table">
                <table>
                  <thead><tr><th>Customer</th><th>Orders</th><th>Units</th><th>Revenue</th></tr></thead>
                  <tbody>{report.customer_activity.map((row) => (
                    <tr key={row.customer}><td>{row.customer}</td><td>{row.orders}</td><td>{row.units}</td><td>{formatMoney(row.revenue)}</td></tr>
                  ))}</tbody>
                </table>
                {report.customer_activity.length === 0 && <p>No customer activity for this period.</p>}
              </div>
            </article>
          </div>
        </>
      )}
    </section>
  );
}
