import { useState } from "react";
import { Button, Card, Drawer, Field, Filter, KpiCard, LineChart, Modal, Pill, SearchBox, Table, downloadCsv, inputClass, td as tdBase, tr, useToast } from "./kit";

const td = `${tdBase} whitespace-nowrap`;

// Mock supplier data until the ERP vendor master is connected.
const initialSuppliers = [
  { name: "Najd Meats Co.", category: "Proteins", items: 12, spend: 418000, onTime: 94, terms: "Net 30", rating: 4.8, cr: "1010482910", contact: "+966 55 201 4490" },
  { name: "Almarai Supply", category: "Dairy", items: 18, spend: 312500, onTime: 98, terms: "Net 45", rating: 4.9, cr: "1010227731", contact: "+966 11 470 0005" },
  { name: "Gulf Bakery", category: "Bakery", items: 9, spend: 184200, onTime: 88, terms: "Net 15", rating: 4.4, cr: "2050119842", contact: "+966 13 812 3340" },
  { name: "Fresh Farms", category: "Produce", items: 15, spend: 142800, onTime: 91, terms: "Net 30", rating: 4.6, cr: "4030288170", contact: "+966 12 690 7712" },
];

const supplied = [
  { item: "Burger Patty 150g", unit: "kg", price: 44.5, change: 6.4 },
  { item: "Ribeye", unit: "kg", price: 148, change: 2.1 },
  { item: "Chicken Breast", unit: "kg", price: 26, change: -1.8 },
];

const priceItems = {
  "Burger Patty 150g": {
    history: [41.2, 41.6, 42.3, 42.1, 42.0, 43.4, 44.1, 44.5],
    offers: [
      { supplier: "Najd Meats Co.", price: 44.5, change: 1.2 },
      { supplier: "Al-Watania Provisions", price: 46.8, change: 6.4 },
      { supplier: "Prime Cuts Arabia", price: 48.2, change: 8.1 },
    ],
  },
  "Cheddar Cheese": {
    history: [68, 68.5, 69, 70.2, 70.4, 71.1, 71.6, 72],
    offers: [
      { supplier: "Almarai Supply", price: 72, change: 2.4 },
      { supplier: "Saudi Dairy", price: 73.5, change: 3.1 },
      { supplier: "Al-Watania Provisions", price: 75.9, change: 5.8 },
    ],
  },
  "Brioche Bun": {
    history: [3.6, 3.6, 3.7, 3.7, 3.8, 3.9, 4.0, 4.0],
    offers: [
      { supplier: "Gulf Bakery", price: 4.0, change: 4.1 },
      { supplier: "Golden Oven", price: 4.2, change: 2.0 },
      { supplier: "Al-Watania Provisions", price: 4.6, change: 7.2 },
    ],
  },
};

const categories = ["All Categories", "Proteins", "Dairy", "Bakery", "Produce"];
const sar = (value) => `SAR ${Math.round(value).toLocaleString("en-US")}`;

function AddSupplierModal({ onClose, onSave }) {
  const [form, setForm] = useState({ name: "", cr: "", contact: "", terms: "Net 30", categories: "" });
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));
  const valid = form.name.trim() && /^\d{10}$/.test(form.cr.trim());
  return (
    <Modal title="Add Supplier" onClose={onClose} width={520}>
      <form
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (valid) onSave(form);
        }}
      >
        <Field label="Supplier Name">
          <input autoFocus value={form.name} onChange={set("name")} placeholder="Najd Meats Co." className={inputClass} />
        </Field>
        <Field label="CR Number" hint={form.cr && !/^\d{10}$/.test(form.cr.trim()) ? "CR number must be 10 digits" : undefined}>
          <input value={form.cr} onChange={set("cr")} inputMode="numeric" placeholder="1010482910" className={inputClass} />
        </Field>
        <Field label="Contact Details">
          <input value={form.contact} onChange={set("contact")} placeholder="+966 55 201 4490 · orders@supplier.sa" className={inputClass} />
        </Field>
        <Field label="Payment Terms">
          <select value={form.terms} onChange={set("terms")} className={inputClass}>
            {["Net 15", "Net 30", "Net 45", "Net 60", "Cash on Delivery"].map((term) => (
              <option key={term}>{term}</option>
            ))}
          </select>
        </Field>
        <Field label="Supplied Categories">
          <input value={form.categories} onChange={set("categories")} placeholder="Proteins, Poultry, Frozen" className={inputClass} />
        </Field>
        <Button type="submit" variant="primary" icon="plus" disabled={!valid} className="w-full">
          Save Supplier
        </Button>
      </form>
    </Modal>
  );
}

function SupplierDrawer({ supplier, onClose, onEdit }) {
  return (
    <Drawer
      title={supplier.name}
      onClose={onClose}
      width={560}
      header={
        <div className="flex flex-1 items-center justify-between gap-3 pr-2">
          <div className="flex items-center gap-2">
            <h2 className="text-base font-semibold leading-[1.5] text-ink">{supplier.name}</h2>
            <Pill tone="warning">{supplier.rating} ★</Pill>
          </div>
          <Button icon="plus" className="h-9 px-3 text-[12px]" onClick={onEdit}>
            Edit
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <dl className="flex flex-col gap-2 rounded-xl bg-secondary-soft/50 p-4 text-[12px] leading-[1.5]">
          {[
            ["Category", supplier.category],
            ["CR Number", supplier.cr],
            ["Contact", supplier.contact],
            ["Payment Terms", supplier.terms.startsWith("Net") ? `${supplier.terms} Days` : supplier.terms],
            ["On-Time Delivery", `${supplier.onTime}%`],
          ].map(([label, value]) => (
            <div key={label} className="flex justify-between gap-4">
              <dt className="text-muted">{label}</dt>
              <dd className="font-medium text-ink">{value}</dd>
            </div>
          ))}
        </dl>
        <div>
          <h3 className="mb-2 text-sm font-semibold leading-[1.5] text-ink">Supplied Items</h3>
          <Table head={["Item", "Unit", "Current Price", "Last Change %"]} minWidth={400}>
            {supplied.map((row) => (
              <tr key={row.item} className={tr}>
                <td className={`${td} font-medium`}>{row.item}</td>
                <td className={td}>{row.unit}</td>
                <td className={td}>SAR {row.price.toFixed(2)}</td>
                <td className={td}>
                  <Pill tone={row.change > 0 ? "danger" : "success"}>
                    {row.change > 0 ? "+" : ""}
                    {row.change}%
                  </Pill>
                </td>
              </tr>
            ))}
          </Table>
        </div>
      </div>
    </Drawer>
  );
}

export default function SuppliersView({ period, periods, setPeriod, openMenu, setOpenMenu, menusRef }) {
  const [suppliers, setSuppliers] = useState(initialSuppliers);
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("All Categories");
  const [item, setItem] = useState("Burger Patty 150g");
  const [adding, setAdding] = useState(false);
  const [selected, setSelected] = useState(null);
  const [toast, showToast] = useToast();

  const text = query.trim().toLowerCase();
  const rows = suppliers.filter((row) => (category === "All Categories" || row.category === category) && (!text || `${row.name} ${row.category}`.toLowerCase().includes(text)));
  const { history, offers } = priceItems[item];
  const sorted = [...offers].sort((a, b) => a.price - b.price);
  const avg = offers.reduce((sum, row) => sum + row.price, 0) / offers.length;

  function exportCsv() {
    downloadCsv("suppliers.csv", [["Supplier", "Category", "Items", "Spend (SAR)", "On-Time %", "Terms", "Rating"], ...rows.map((row) => [row.name, row.category, row.items, row.spend, row.onTime, row.terms, row.rating])]);
    showToast("Suppliers exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <SearchBox value={query} onChange={setQuery} placeholder="Search supplier or item..." className="w-full sm:w-[240px]" />
        <Filter id="category" value={category} options={categories} onChange={setCategory} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <div className="ml-auto flex gap-3">
          <Button icon="download" onClick={exportCsv}>
            Export
          </Button>
          <Button variant="primary" icon="plus" onClick={() => setAdding(true)}>
            Add Supplier
          </Button>
        </div>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Total Suppliers" value={String(suppliers.length + 19)} icon="home-03" note="18 active · verified" tone="up" />
        <KpiCard label="Period Spend" prefix="SAR" value="1,204,000" icon="file-dollar" note="▲ 3.1% vs last month" />
        <KpiCard label="Items with Price Increase" value="8" icon="alert-circle" note="More than 5% · alert" tone="down" />
        <KpiCard label="Avg Price Change" value="+2.3%" icon="chart-analysis" note="Across 64 items · 30-day avg" tone="warn" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[1.4fr_1fr]">
        <Card title="Suppliers">
          <Table head={["Supplier", "Category", "Items", "Spend", "On-Time", "Terms", "Rating"]} minWidth={560}>
            {rows.map((row) => (
              <tr key={row.name} className={`${tr} cursor-pointer hover:bg-[#FAFAFA]`} onClick={() => setSelected(row.name)}>
                <td className={`${td} font-medium`}>{row.name}</td>
                <td className={td}>{row.category}</td>
                <td className={td}>{row.items}</td>
                <td className={td}>{sar(row.spend)}</td>
                <td className={td}>{row.onTime}%</td>
                <td className={td}>{row.terms}</td>
                <td className={`${td} text-warning`}>★ {row.rating}</td>
              </tr>
            ))}
            {!rows.length && (
              <tr>
                <td colSpan={7} className={`${td} py-8 text-center text-muted`}>
                  No suppliers match your search.
                </td>
              </tr>
            )}
          </Table>
        </Card>
        <Card title="Item Price History" action={<Filter id="price-item" value={item} options={Object.keys(priceItems)} onChange={setItem} openMenu={openMenu} setOpenMenu={setOpenMenu} />}>
          <LineChart lines={[{ values: history, color: "#173046" }]} labels={["Oct", "", "", "Nov", "", "", "Dec", ""]} height={200} format={(value) => value.toFixed(0)} />
        </Card>
      </section>

      <Card title={`Cross-Supplier Price Comparison · ${item} (per ${item === "Brioche Bun" ? "pc" : "kg"})`}>
        <Table head={["Supplier", "Latest Price", "Price Change %", "Status"]} minWidth={520}>
          {sorted.map((row, index) => (
            <tr key={row.supplier} className={tr}>
              <td className={`${td} font-medium`}>{row.supplier}</td>
              <td className={td}>
                SAR {row.price.toFixed(2)} / {item === "Brioche Bun" ? "pc" : "kg"}
              </td>
              <td className={td}>
                <Pill tone={row.change > 5 ? "danger" : "info"}>+{row.change}%</Pill>
              </td>
              <td className={td}>{index === 0 ? <Pill tone="success">Cheapest</Pill> : index === sorted.length - 1 ? <span className="text-muted">Highest</span> : <span className="text-muted">{row.price > avg ? "Above Avg" : "Below Avg"}</span>}</td>
            </tr>
          ))}
        </Table>
      </Card>

      {adding && (
        <AddSupplierModal
          onClose={() => setAdding(false)}
          onSave={(form) => {
            setSuppliers((current) => [...current, { name: form.name.trim(), category: form.categories.split(",")[0]?.trim() || "General", items: 0, spend: 0, onTime: 100, terms: form.terms, rating: 0, cr: form.cr.trim(), contact: form.contact || "—" }]);
            setAdding(false);
            showToast(`${form.name.trim()} added`);
          }}
        />
      )}
      {selected && <SupplierDrawer supplier={suppliers.find((row) => row.name === selected)} onClose={() => setSelected(null)} onEdit={() => showToast("Supplier editing opens in the ERP vendor master")} />}
      {toast}
    </div>
  );
}
