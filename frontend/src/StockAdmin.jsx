import { useCallback, useEffect, useState } from "react";
import { getApiError } from "./apiError.js";

const EMPTY_ITEM = {
  sku: "",
  brand: "Jaquar",
  category: "",
  name: "",
  description: "",
  unit: "pieces",
  cost_price: "",
  selling_price: "",
  in_hand: "",
  reserved: "",
  sold: "",
  reorder_level: "",
  active: true,
};

function numberOrZero(value) {
  return value === "" ? 0 : Number(value);
}

function itemPayload(item) {
  return {
    ...item,
    cost_price: numberOrZero(item.cost_price),
    selling_price: numberOrZero(item.selling_price),
    in_hand: numberOrZero(item.in_hand),
    reserved: numberOrZero(item.reserved),
    sold: numberOrZero(item.sold),
    reorder_level: numberOrZero(item.reorder_level),
  };
}

function formatMoney(value) {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(value || 0);
}

function StatusBadge({ status }) {
  return <span className={`stock-status stock-status-${status}`}>{status.replace("_", " ")}</span>;
}

export default function StockAdmin({ api }) {
  const [items, setItems] = useState([]);
  const [summary, setSummary] = useState({});
  const [brands, setBrands] = useState([]);
  const [categories, setCategories] = useState([]);
  const [draft, setDraft] = useState(EMPTY_ITEM);
  const [editing, setEditing] = useState(null);
  const [filters, setFilters] = useState({
    brand: "",
    category: "",
    status: "",
    search: "",
    active: "",
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [brandDraft, setBrandDraft] = useState("");
  const [categoryDraft, setCategoryDraft] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    const query = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => {
      if (value !== "") query.set(key, value);
    });
    try {
      const [stockItems, stockSummary, brandItems, categoryItems] = await Promise.all([
        api(`/admin/stock${query.size ? `?${query}` : ""}`),
        api("/admin/stock/summary"),
        api("/admin/stock/brands"),
        api("/admin/stock/categories"),
      ]);
      setItems(stockItems);
      setSummary(stockSummary);
      setBrands(brandItems);
      setCategories(categoryItems);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  }, [api, filters]);

  useEffect(() => {
    load();
  }, [load]);

  const saveNew = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await api("/admin/stock", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(itemPayload(draft)),
      });
      setDraft(EMPTY_ITEM);
      setNotice("Stock item added.");
      await load();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  };

  const saveEdit = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      await api(`/admin/stock/${editing.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(itemPayload(editing)),
      });
      setEditing(null);
      setNotice("Stock item updated.");
      await load();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  };

  const toggleActive = async (item) => {
    setError("");
    try {
      await api(`/admin/stock/${item.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active: !item.active }),
      });
      setNotice(`Stock item ${item.active ? "disabled" : "enabled"}.`);
      await load();
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const saveBrand = async (event) => {
    event.preventDefault();
    setError("");
    setNotice("");
    try {
      await api("/admin/stock/brands", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: brandDraft }),
      });
      setBrandDraft("");
      setNotice("Brand added.");
      await load();
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const toggleBrand = async (brand) => {
    setError("");
    try {
      await api(`/admin/stock/brands/${brand.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active: !brand.active }),
      });
      await load();
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const saveCategory = async (event) => {
    event.preventDefault();
    setError("");
    setNotice("");
    try {
      await api("/admin/stock/categories", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: categoryDraft }),
      });
      setCategoryDraft("");
      setNotice("Category added.");
      await load();
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const toggleCategory = async (category) => {
    setError("");
    try {
      await api(`/admin/stock/categories/${category.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active: !category.active }),
      });
      await load();
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const importFile = async (event) => {
    const file = event.target.files[0];
    if (!file) return;
    setImporting(true);
    setError("");
    setNotice("");
    try {
      const form = new FormData();
      form.append("file", file);
      const result = await api("/admin/stock/import", { method: "POST", body: form });
      setNotice(`${result.created} added and ${result.updated} updated.`);
      await load();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setImporting(false);
      event.target.value = "";
    }
  };

  const download = async (path, filename) => {
    setError("");
    try {
      const response = await fetch(`/api${path}`, { credentials: "include" });
      if (!response.ok) throw new Error(await getApiError(response, "Download failed"));
      const url = URL.createObjectURL(await response.blob());
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (requestError) {
      setError(requestError.message);
    }
  };

  const exportFiltered = () => {
    const query = new URLSearchParams();
    Object.entries(filters).forEach(([key, value]) => {
      if (value !== "") query.set(key, value);
    });
    download(`/admin/stock/export.xlsx${query.size ? `?${query}` : ""}`, "stock-export.xlsx");
  };

  const updateDraft = (field, value) => setDraft((current) => ({ ...current, [field]: value }));
  const updateEditing = (field, value) => setEditing((current) => ({ ...current, [field]: value }));

  return (
    <section className="stock-admin">
      {error && <p className="stock-error" role="alert">{error}</p>}
      {notice && <p className="stock-notice" role="status">{notice}</p>}

      <div className="stock-summary">
        <div><b>{summary.sku_count ?? 0}</b><span>Total SKUs</span></div>
        <div><b>{summary.in_hand ?? 0}</b><span>In hand</span></div>
        <div><b>{summary.available ?? 0}</b><span>Available</span></div>
        <div className="stock-warning"><b>{summary.low_stock ?? 0}</b><span>Low stock</span></div>
        <div className="stock-danger"><b>{summary.out_of_stock ?? 0}</b><span>Out of stock</span></div>
        <div><b>{formatMoney(summary.stock_cost_value)}</b><span>Stock cost</span></div>
      </div>

      <div className="stock-toolbar">
        <div>
          <h2>Stock maintenance</h2>
          <p>Manage inventory across your configured brands and categories.</p>
        </div>

        <div className="stock-directory">
          <div>
            <h3>Brands</h3>
            <form onSubmit={saveBrand}>
              <input required maxLength="80" value={brandDraft} placeholder="New brand"
                onChange={(event) => setBrandDraft(event.target.value)} />
              <button type="submit">Add</button>
            </form>
            <div className="stock-directory-list">
              {brands.map((brand) => (
                <span key={brand.id} className={!brand.active ? "disabled" : ""}>
                  {brand.name}
                  <button type="button" onClick={() => toggleBrand(brand)}>{brand.active ? "Disable" : "Enable"}</button>
                </span>
              ))}
            </div>
          </div>
          <div>
            <h3>Categories</h3>
            <form onSubmit={saveCategory}>
              <input required maxLength="120" value={categoryDraft} placeholder="New category"
                onChange={(event) => setCategoryDraft(event.target.value)} />
              <button type="submit">Add</button>
            </form>
            <div className="stock-directory-list">
              {categories.map((category) => (
                <span key={category.id} className={!category.active ? "disabled" : ""}>
                  {category.name}
                  <button type="button" onClick={() => toggleCategory(category)}>{category.active ? "Disable" : "Enable"}</button>
                </span>
              ))}
            </div>
          </div>
        </div>
        <div className="stock-actions">
          <button type="button" className="stock-secondary" onClick={() => download("/admin/stock/template.xlsx", "stock-template.xlsx")}>
            Download template
          </button>
          <button type="button" className="stock-secondary" onClick={exportFiltered}>Export Excel</button>
          <label className="stock-upload">
            {importing ? "Importing…" : "Import Excel / PDF"}
            <input hidden type="file" accept=".xlsx,.pdf" disabled={importing} onChange={importFile} />
          </label>
        </div>
      </div>

      <form className="stock-create" onSubmit={saveNew}>
        <h3>Add stock item</h3>
        <div className="stock-fields">
          <label>SKU<input required maxLength="80" value={draft.sku} onChange={(event) => updateDraft("sku", event.target.value)} /></label>
          <label>Brand<select value={draft.brand} onChange={(event) => updateDraft("brand", event.target.value)}>
            {brands.filter((brand) => brand.active).map((brand) => <option key={brand.id}>{brand.name}</option>)}
          </select></label>
          <label>Category<input required maxLength="120" list="stock-categories" value={draft.category} onChange={(event) => updateDraft("category", event.target.value)} /></label>
          <label>Item name<input required maxLength="200" value={draft.name} onChange={(event) => updateDraft("name", event.target.value)} /></label>
          <label>Unit<input required maxLength="40" value={draft.unit} onChange={(event) => updateDraft("unit", event.target.value)} /></label>
          <label>Cost price<input type="number" min="0" step="0.01" value={draft.cost_price} onChange={(event) => updateDraft("cost_price", event.target.value)} /></label>
          <label>Wholesale price<input type="number" min="0" step="0.01" value={draft.selling_price} onChange={(event) => updateDraft("selling_price", event.target.value)} /></label>
          <label>In hand<input type="number" min="0" step="1" value={draft.in_hand} onChange={(event) => updateDraft("in_hand", event.target.value)} /></label>
          <label>Reserved<input type="number" min="0" step="1" value={draft.reserved} onChange={(event) => updateDraft("reserved", event.target.value)} /></label>
          <label>Sold<input type="number" min="0" step="1" value={draft.sold} onChange={(event) => updateDraft("sold", event.target.value)} /></label>
          <label>Low-stock level<input type="number" min="0" step="1" value={draft.reorder_level} onChange={(event) => updateDraft("reorder_level", event.target.value)} /></label>
          <label className="stock-description">Description<textarea rows="2" value={draft.description} onChange={(event) => updateDraft("description", event.target.value)} /></label>
        </div>
        <button type="submit" disabled={saving}>Add stock item</button>
      </form>

      <div className="stock-filter-bar">
        <label>Search<input value={filters.search} placeholder="SKU, item or category" onChange={(event) => setFilters({ ...filters, search: event.target.value })} /></label>
        <label>Brand<select value={filters.brand} onChange={(event) => setFilters({ ...filters, brand: event.target.value })}>
          <option value="">All brands</option>{brands.map((brand) => <option key={brand.id}>{brand.name}</option>)}
        </select></label>
        <label>Category<select value={filters.category} onChange={(event) => setFilters({ ...filters, category: event.target.value })}>
          <option value="">All categories</option>{categories.map((category) => <option key={category.id}>{category.name}</option>)}
        </select></label>
        <label>Status<select value={filters.status} onChange={(event) => setFilters({ ...filters, status: event.target.value })}>
          <option value="">All stock statuses</option>
          <option value="in_stock">In stock</option>
          <option value="low_stock">Low stock</option>
          <option value="out_of_stock">Out of stock</option>
        </select></label>
        <label>Visibility<select value={filters.active} onChange={(event) => setFilters({ ...filters, active: event.target.value })}>
          <option value="">Active + disabled</option>
          <option value="true">Active</option>
          <option value="false">Disabled</option>
        </select></label>
      </div>

      {editing && (
        <form className="stock-edit" onSubmit={saveEdit}>
          <h3>Edit {editing.sku}</h3>
          <div className="stock-fields">
            <label>SKU<input required value={editing.sku} onChange={(event) => updateEditing("sku", event.target.value)} /></label>
            <label>Brand<select value={editing.brand} onChange={(event) => updateEditing("brand", event.target.value)}>
              {brands.filter((brand) => brand.active).map((brand) => <option key={brand.id}>{brand.name}</option>)}
            </select></label>
            <label>Category<input required list="stock-categories" value={editing.category} onChange={(event) => updateEditing("category", event.target.value)} /></label>
            <label>Item name<input required value={editing.name} onChange={(event) => updateEditing("name", event.target.value)} /></label>
            <label>Unit<input required value={editing.unit} onChange={(event) => updateEditing("unit", event.target.value)} /></label>
            <label>Cost price<input type="number" min="0" step="0.01" value={editing.cost_price} onChange={(event) => updateEditing("cost_price", event.target.value)} /></label>
            <label>Wholesale price<input type="number" min="0" step="0.01" value={editing.selling_price} onChange={(event) => updateEditing("selling_price", event.target.value)} /></label>
            <label>In hand<input type="number" min="0" step="1" value={editing.in_hand} onChange={(event) => updateEditing("in_hand", event.target.value)} /></label>
            <label>Reserved<input type="number" min="0" step="1" value={editing.reserved} onChange={(event) => updateEditing("reserved", event.target.value)} /></label>
            <label>Sold<input type="number" min="0" step="1" value={editing.sold} onChange={(event) => updateEditing("sold", event.target.value)} /></label>
            <label>Low-stock level<input type="number" min="0" step="1" value={editing.reorder_level} onChange={(event) => updateEditing("reorder_level", event.target.value)} /></label>
            <label className="stock-description">Description<textarea rows="2" value={editing.description} onChange={(event) => updateEditing("description", event.target.value)} /></label>
          </div>
          <div className="stock-edit-actions">
            <button type="button" className="stock-secondary" onClick={() => setEditing(null)}>Cancel</button>
            <button type="submit" disabled={saving}>Save changes</button>
          </div>
        </form>
      )}

      <div className="stock-table">
        {loading ? <p>Loading stock…</p> : items.length === 0 ? <p>No stock items match these filters.</p> : (
          <table>
            <thead><tr><th>SKU / item</th><th>Brand</th><th>Category</th><th>In hand</th><th>Reserved</th><th>Available</th><th>Sold</th><th>Wholesale</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>{items.map((item) => (
              <tr key={item.id} className={!item.active ? "stock-disabled" : ""}>
                <td><strong>{item.sku}</strong><span>{item.name}</span></td>
                <td>{item.brand}</td><td>{item.category}</td><td>{item.in_hand}</td><td>{item.reserved}</td>
                <td>{item.available}</td><td>{item.sold}</td><td>{formatMoney(item.selling_price)}</td>
                <td><StatusBadge status={item.status} /></td>
                <td><div className="stock-row-actions">
                  <button type="button" className="stock-secondary" onClick={() => setEditing({ ...item })}>Edit</button>
                  <button type="button" className="stock-secondary" onClick={() => toggleActive(item)}>{item.active ? "Disable" : "Enable"}</button>
                </div></td>
              </tr>
            ))}</tbody>
          </table>
        )}
      </div>
      <datalist id="stock-categories">
        {categories.filter((category) => category.active).map((category) => <option key={category.id} value={category.name} />)}
      </datalist>
    </section>
  );
}
