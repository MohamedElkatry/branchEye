import { useState } from "react";
import { createProduct, getCompany, getList, getProducts, messageOf, updateProduct } from "../auth/api";
import { ListCard, StatusField, statusOf } from "./CompanyLists";
import { Button, Card, Field, Filter, Modal, Pill, SearchBox, Table, Tabs, downloadCsv, inputClass, td, tr, useToast } from "./kit";
import { LoadingCard, useLoaded, withItem } from "./loaded";

// The company's products and their categories, from the API (backend/README.md, "Branches and products").
// Not in Figma yet. A product's cost will come from its recipe, which the API doesn't have yet.

const MAX_PRICE = 1_000_000;
const tabs = ["Products", "Categories"];
const allCategories = "All Categories";
const statusOptions = ["All Statuses", "Active", "Turned Off"];

const formatPrice = (value) => value.toLocaleString("en-US", { minimumFractionDigits: 2 });

const loadProducts = () =>
  Promise.all([getProducts(), getList("product-categories"), getCompany()]).then(([products, categories, company]) => ({ products, categories, currency: company.currency }));

// product: the one to edit, or null to add a new one.
function ProductModal({ product, categories, currency, onClose, onSaved }) {
  // A product keeps its category when that is turned off, but can't move to one that is.
  const choices = categories.filter((item) => item.isActive || item.id === product?.categoryId);
  const [name, setName] = useState(product?.name ?? "");
  const [categoryId, setCategoryId] = useState(product?.categoryId ?? choices[0].id);
  const [price, setPrice] = useState(product ? String(product.price) : "");
  const [isActive, setIsActive] = useState(product?.isActive ?? true);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");

  const priceOk = /^\d+(\.\d+)?$/.test(price.trim()) && Number(price) <= MAX_PRICE;
  const valid = name.trim() && priceOk;

  async function save(event) {
    event.preventDefault();
    if (!valid || busy) return;
    setFailure("");
    setBusy(true);
    try {
      const body = { name, categoryId, price: Number(price) };
      onSaved(await (product ? updateProduct(product.id, { ...body, isActive }) : createProduct(body)));
    } catch (error) {
      setFailure(messageOf(error));
      setBusy(false);
    }
  }

  return (
    <Modal title={product ? "Edit Product" : "Add Product"} onClose={onClose} width={460}>
      <form className="flex flex-col gap-4" onSubmit={save}>
        <Field label="Product Name" hint="Add each size as its own product, such as Latte (Large).">
          <input autoFocus value={name} onChange={(event) => setName(event.target.value)} maxLength={100} className={inputClass} />
        </Field>
        <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2">
          <Field label="Category">
            <select value={categoryId} onChange={(event) => setCategoryId(Number(event.target.value))} className={inputClass}>
              {choices.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.isActive ? item.name : `${item.name} (turned off)`}
                </option>
              ))}
            </select>
          </Field>
          <Field label={`Price (${currency})`} hint={priceOk || !price.trim() ? "Before VAT" : `Enter a price from 0 to ${MAX_PRICE.toLocaleString("en-US")}`}>
            <input value={price} onChange={(event) => setPrice(event.target.value)} inputMode="decimal" placeholder="0.00" className={inputClass} />
          </Field>
        </div>
        {product && <StatusField isActive={isActive} onChange={setIsActive} />}
        {failure && (
          <p role="alert" className="text-[12px] font-medium leading-[1.5] text-danger">
            {failure}
          </p>
        )}
        <div className="flex justify-end gap-3">
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" className="!h-10" disabled={!valid || busy}>
            {product ? "Save Changes" : "Add Product"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export default function ProductsView({ openMenu, setOpenMenu, menusRef }) {
  const { data, setData, failure, reload } = useLoaded(loadProducts);
  const [tab, setTab] = useState(tabs[0]);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState(allCategories);
  const [status, setStatus] = useState(statusOptions[0]);
  const [dialog, setDialog] = useState(null); // { product }, with null for a new one
  const [toast, showToast] = useToast();

  if (!data) return <LoadingCard what="products" failure={failure} onRetry={reload} />;

  const { products, categories, currency } = data;
  const nameOf = (id) => categories.find((item) => item.id === id)?.name ?? "—";
  const canAdd = categories.some((item) => item.isActive);

  function saved(key, item, isNew) {
    setData((current) => ({ ...current, [key]: withItem(current[key], item) }));
    setDialog(null);
    showToast(`${item.name} ${isNew ? "added" : "updated"}`);
  }

  const categoryNames = categories.map((item) => item.name);
  // The category may have been renamed since it was chosen.
  const activeCategory = categoryNames.includes(category) ? category : allCategories;
  const text = query.trim().toLowerCase();
  const rows = products.filter(
    (item) => (activeCategory === allCategories || nameOf(item.categoryId) === activeCategory) && (status === statusOptions[0] || statusOf(item) === status) && (!text || item.name.toLowerCase().includes(text)),
  );

  function exportCsv() {
    downloadCsv("products.csv", [["Product", "Category", `Price (${currency}, before VAT)`, "Status"], ...rows.map((item) => [item.name, nameOf(item.categoryId), item.price, statusOf(item)])]);
    showToast("Products list exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Tabs options={tabs} value={tab} onChange={setTab} label="Products section" />
      </div>

      {tab === "Categories" ? (
        <ListCard
          list="product-categories"
          title="Categories"
          subtitle="Every product is in one of them"
          entry="Category"
          items={categories}
          onSaved={(item, isNew) => saved("categories", item, isNew)}
        />
      ) : products.length === 0 ? (
        <Card>
          <div className="flex flex-col items-center gap-4 py-10 text-center">
            <div>
              <h2 className="text-sm font-semibold leading-[1.5] text-ink">No products yet</h2>
              <p className="text-[12px] leading-[1.5] text-muted">{canAdd ? "Add your first product to get started." : "Every product needs a category, so add one first."}</p>
            </div>
            <Button variant="primary" icon="plus" onClick={() => (canAdd ? setDialog({ product: null }) : setTab("Categories"))}>
              {canAdd ? "Add Product" : "Add a Category"}
            </Button>
          </div>
        </Card>
      ) : (
        <>
          <div ref={menusRef} className="flex flex-wrap items-center gap-3">
            <SearchBox value={query} onChange={setQuery} placeholder="Search products..." className="w-full sm:w-[260px]" />
            <Filter id="product-category" value={activeCategory} options={[allCategories, ...categoryNames]} onChange={setCategory} openMenu={openMenu} setOpenMenu={setOpenMenu} />
            <Filter id="product-status" value={status} options={statusOptions} onChange={setStatus} openMenu={openMenu} setOpenMenu={setOpenMenu} />
            <div className="ml-auto flex gap-3">
              <Button variant="primary" icon="plus" disabled={!canAdd} onClick={() => setDialog({ product: null })}>
                Add Product
              </Button>
              <Button icon="download" onClick={exportCsv}>
                Export
              </Button>
            </div>
          </div>
          {!canAdd && <p className="text-[12px] leading-[1.5] text-muted">Every category is turned off. Turn one on in Categories to add a product.</p>}

          <Card title="Products List" subtitle={`${products.length} ${products.length === 1 ? "product" : "products"}, prices before VAT`}>
            <Table head={["Product", "Category", `Price (${currency})`, "Status", "Actions"]} minWidth={600}>
              {rows.map((item) => (
                <tr key={item.id} className={tr}>
                  <td className={`${td} font-medium`}>{item.name}</td>
                  <td className={td}>{nameOf(item.categoryId)}</td>
                  <td className={`${td} tabular-nums`}>{formatPrice(item.price)}</td>
                  <td className={td}>
                    <Pill tone={item.isActive ? "success" : "neutral"}>{statusOf(item)}</Pill>
                  </td>
                  <td className={td}>
                    <Button variant="ghost" className="!h-8 px-3 text-[12px]" onClick={() => setDialog({ product: item })}>
                      Edit
                    </Button>
                  </td>
                </tr>
              ))}
              {rows.length === 0 && (
                <tr>
                  <td colSpan={5} className="py-8 text-center text-[12px] text-muted">
                    No products match your filters.
                  </td>
                </tr>
              )}
            </Table>
          </Card>
        </>
      )}

      {dialog && <ProductModal product={dialog.product} categories={categories} currency={currency} onClose={() => setDialog(null)} onSaved={(item) => saved("products", item, !dialog.product)} />}
      {toast}
    </div>
  );
}
