import { useCallback, useEffect, useState } from "react";

const EMPTY_ITEM = {
  kind: "product",
  name: "",
  description: "",
  price: "",
  stock_quantity: "",
  stock_unit: "units",
  active: true,
};

function itemPayload(item) {
  return {
    ...item,
    price: item.price === "" ? null : Number(item.price),
    stock_quantity: item.stock_quantity === "" ? null : Number(item.stock_quantity),
  };
}

function CatalogEditor({ item, api, onSaved }) {
  const [draft, setDraft] = useState({ ...item });
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => setDraft({ ...item }), [item]);

  const save = async () => {
    setSaving(true);
    setError("");
    try {
      const saved = await api(`/admin/catalog/${item.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(itemPayload(draft)),
      });
      onSaved(saved);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  };

  return (
    <article className="catalog-editor">
      <div className="catalog-fields">
        <label>
          Type
          <select value={draft.kind} onChange={(event) => setDraft({ ...draft, kind: event.target.value })}>
            <option value="product">Product</option>
            <option value="service">Service</option>
          </select>
        </label>
        <label>
          Name
          <input value={draft.name} maxLength="200"
            onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
        </label>
        <label>
          Price
          <input type="number" min="0" step="0.01" value={draft.price ?? ""}
            onChange={(event) => setDraft({ ...draft, price: event.target.value })} />
        </label>
        <label>
          Stock
          <input type="number" min="0" step="1" value={draft.stock_quantity ?? ""}
            disabled={draft.kind === "service"}
            onChange={(event) => setDraft({ ...draft, stock_quantity: event.target.value })} />
        </label>
        <label>
          Unit
          <input value={draft.stock_unit} maxLength="40"
            onChange={(event) => setDraft({ ...draft, stock_unit: event.target.value })} />
        </label>
        <label className="catalog-active">
          <input type="checkbox" checked={draft.active}
            onChange={(event) => setDraft({ ...draft, active: event.target.checked })} />
          Active
        </label>
        <label className="catalog-description">
          Description
          <textarea rows="3" value={draft.description}
            onChange={(event) => setDraft({ ...draft, description: event.target.value })} />
        </label>
      </div>
      {error && <p className="catalog-error" role="alert">{error}</p>}
      <button type="button" disabled={saving || !draft.name.trim()} onClick={save}>
        {saving ? "Saving…" : "Save changes"}
      </button>
    </article>
  );
}

export default function CatalogAdmin({ api, refreshKey }) {
  const [items, setItems] = useState([]);
  const [draft, setDraft] = useState(EMPTY_ITEM);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    api("/admin/catalog")
      .then(setItems)
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [api]);

  useEffect(load, [load, refreshKey]);

  const create = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const item = await api("/admin/catalog", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(itemPayload(draft)),
      });
      setItems((current) => [item, ...current]);
      setDraft(EMPTY_ITEM);
      setNotice("Catalog item added.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  };

  const saveItem = (updated) => {
    setItems((current) => current.map((item) => item.id === updated.id ? updated : item));
    setNotice("Catalog item updated.");
  };

  return (
    <section className="catalog-admin">
      {error && <p className="catalog-error" role="alert">{error}</p>}
      {notice && <p className="catalog-notice" role="status">{notice}</p>}
      <form className="catalog-create" onSubmit={create}>
        <h2>Add catalog item</h2>
        <div className="catalog-fields">
          <label>
            Type
            <select value={draft.kind} onChange={(event) => setDraft({ ...draft, kind: event.target.value })}>
              <option value="product">Product</option>
              <option value="service">Service</option>
            </select>
          </label>
          <label>
            Name
            <input required value={draft.name} maxLength="200"
              onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
          </label>
          <label>
            Price
            <input type="number" min="0" step="0.01" value={draft.price}
              onChange={(event) => setDraft({ ...draft, price: event.target.value })} />
          </label>
          <label>
            Stock
            <input type="number" min="0" step="1" value={draft.stock_quantity}
              disabled={draft.kind === "service"}
              onChange={(event) => setDraft({ ...draft, stock_quantity: event.target.value })} />
          </label>
          <label>
            Unit
            <input value={draft.stock_unit} maxLength="40"
              onChange={(event) => setDraft({ ...draft, stock_unit: event.target.value })} />
          </label>
          <label className="catalog-active">
            <input type="checkbox" checked={draft.active}
              onChange={(event) => setDraft({ ...draft, active: event.target.checked })} />
            Active
          </label>
          <label className="catalog-description">
            Description
            <textarea rows="3" value={draft.description}
              onChange={(event) => setDraft({ ...draft, description: event.target.value })} />
          </label>
        </div>
        <button type="submit" disabled={saving || !draft.name.trim()}>
          {saving ? "Adding…" : "Add item"}
        </button>
      </form>
      <div className="catalog-list">
        <h2>Catalog items</h2>
        {loading && <p>Loading catalog…</p>}
        {!loading && items.length === 0 && <p>No catalog items yet. Upload a PDF or add one manually.</p>}
        {items.map((item) => <CatalogEditor key={item.id} item={item} api={api} onSaved={saveItem} />)}
      </div>
    </section>
  );
}
