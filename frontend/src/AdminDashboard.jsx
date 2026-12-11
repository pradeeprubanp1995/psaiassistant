import { useCallback, useEffect, useState } from "react";

function formatMoney(value) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 0,
  }).format(value || 0);
}

function BrandSalesChart({ data }) {
  const max = Math.max(...data.map((row) => row.revenue), 1);
  return (
    <div className="dashboard-brand-chart">
      {data.map((row) => (
        <div key={row.brand}>
          <div><span>{row.brand}</span><b>{formatMoney(row.revenue)}</b></div>
          <div className="dashboard-brand-track">
            <i style={{ width: `${Math.max(3, row.revenue * 100 / max)}%` }} />
          </div>
          <small>{row.units} units sold</small>
        </div>
      ))}
      {data.length === 0 && <p>No sales in the past 15 days.</p>}
    </div>
  );
}

export default function AdminDashboard({ api }) {
  const [dashboard, setDashboard] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api("/admin/dashboard")
      .then(setDashboard)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [api]);

  useEffect(load, [load]);

  const summary = dashboard?.summary || {};

  return (
    <section className="admin-dashboard">
      <div className="dashboard-heading">
        <div><h2>Admin dashboard</h2><p>Sales performance for the past 15 days.</p></div>
        <button type="button" className="stock-secondary" onClick={load}>Refresh</button>
      </div>
      {error && <p className="dashboard-error" role="alert">{error}</p>}
      {loading && <p>Loading dashboard…</p>}
      {!loading && dashboard && (
        <>
          <div className="dashboard-kpis">
            <div><b>{formatMoney(summary.sold_value)}</b><span>Sold value</span></div>
            <div><b>{formatMoney(summary.average_selling_price)}</b><span>Average selling price</span></div>
            <div><b>{summary.sold_units ?? 0}</b><span>Units sold</span></div>
            <div><b>{summary.sales_orders ?? 0}</b><span>Sales orders</span></div>
            <div><b>{summary.active_users ?? 0}</b><span>Active customers</span></div>
          </div>
          <div className="dashboard-grid">
            <article className="dashboard-panel dashboard-panel-wide">
              <h3>Brand-wise overall sales</h3>
              <BrandSalesChart data={dashboard.brand_sales} />
            </article>
            <article className="dashboard-panel">
              <h3>Top 3 users</h3>
              <div className="dashboard-users">
                {dashboard.top_users.map((user, index) => (
                  <div key={user.user_id}>
                    <span>{index + 1}</span>
                    <div><strong>{user.customer}</strong><small>{user.orders} orders · {user.units} units</small></div>
                    <b>{formatMoney(user.revenue)}</b>
                  </div>
                ))}
                {dashboard.top_users.length === 0 && <p>No customer sales in the past 15 days.</p>}
              </div>
            </article>
            <article className="dashboard-panel">
              <h3>Stock snapshot</h3>
              <div className="dashboard-stock">
                <div><b>{summary.stock_in_hand ?? 0}</b><span>In hand</span></div>
                <div><b>{summary.stock_available ?? 0}</b><span>Available</span></div>
                <div><b>{summary.low_stock ?? 0}</b><span>Low stock</span></div>
                <div><b>{summary.out_of_stock ?? 0}</b><span>Out of stock</span></div>
              </div>
            </article>
          </div>
        </>
      )}
    </section>
  );
}
