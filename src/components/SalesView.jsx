import { useMemo, useState } from "react";
import Menu from "./Menu";
import { branches } from "../dashboardData";

// Mock data until the client sends real POS data. Every name below (channels,
// payment methods, categories, products) is data, not layout, so a different
// sector (any business with a point of sale) only changes this block.
const NET_SALES = 5040000; // same total as Overview / Financials
const PREVIOUS_NET = 4500000; // previous period, +12% like Overview

const periodFactor = {
  "This Month": 1,
  "Last Month": 0.89,
  "This Quarter": 2.86,
  "Last Quarter": 2.71,
  "Year to Date (YTD)": 10.6,
  "Last Year": 11.4,
  "Custom Range": 1,
};

// share = % of net sales; prev = share in the previous period
const channels = [
  { name: "In-store", share: 44, prev: 47, color: "#173046" },
  { name: "Takeaway", share: 20, prev: 19, color: "#4280A7" },
  { name: "Own delivery", share: 10, prev: 11, color: "#8DB3CC" },
  { name: "Delivery apps", share: 26, prev: 23, color: "#C4D8E4" },
];

const payments = [
  { name: "Cash", share: 22, prev: 26, color: "#173046" },
  { name: "Card", share: 34, prev: 33, color: "#4280A7" },
  { name: "Mada", share: 30, prev: 29, color: "#8DB3CC" },
  { name: "App payments", share: 14, prev: 12, color: "#C4D8E4" },
];

const categories = [
  { name: "Sandwiches", share: 32, prev: 30, color: "#173046" },
  { name: "Beverages", share: 24, prev: 25, color: "#4280A7" },
  { name: "Main dishes", share: 22, prev: 23, color: "#8DB3CC" },
  { name: "Desserts", share: 12, prev: 11, color: "#C4D8E4" },
  { name: "Sides", share: 10, prev: 11, color: "#E2DFDF" },
];

// units / prevUnits for the whole chain in one month; price in SAR
const products = [
  { name: "Chicken Club Sandwich", category: "Sandwiches", price: 32, units: 15200, prevUnits: 13900 },
  { name: "Iced Spanish Latte", category: "Beverages", price: 21, units: 19800, prevUnits: 20500 },
  { name: "Mixed Grill Plate", category: "Main dishes", price: 58, units: 6100, prevUnits: 6400 },
  { name: "Beef Burger", category: "Sandwiches", price: 36, units: 11200, prevUnits: 10100 },
  { name: "Fresh Orange Juice", category: "Beverages", price: 16, units: 14900, prevUnits: 14200 },
  { name: "Chicken Shawarma Meal", category: "Main dishes", price: 29, units: 9800, prevUnits: 10600 },
  { name: "Pistachio Kunafa", category: "Desserts", price: 27, units: 8400, prevUnits: 7300 },
  { name: "Halloumi Wrap", category: "Sandwiches", price: 24, units: 9100, prevUnits: 9400 },
  { name: "Loaded Fries", category: "Sides", price: 18, units: 12600, prevUnits: 12100 },
  { name: "Cheesecake Slice", category: "Desserts", price: 22, units: 6900, prevUnits: 7200 },
];

// Refunds match "Refunds - 30 K" on Financials. Voids never became sales.
const returns = {
  refunded: { value: 30000, count: 186, prevCount: 171 },
  voided: { value: 12400, count: 95, prevCount: 112 },
};

const branchOptions = ["All branches", ...branches.map((item) => item.name)];

function sar(value) {
  if (value >= 1000000) return `${(value / 1000000).toFixed(2)} M`;
  if (value >= 1000) return `${Math.round(value / 1000).toLocaleString("en-US")} K`;
  return Math.round(value).toLocaleString("en-US");
}

function count(value) {
  return Math.round(value).toLocaleString("en-US");
}

// points = show the difference (for shares), otherwise % change.
function Delta({ now, before, invert = false, points = false }) {
  const change = points ? now - before : before ? ((now - before) / before) * 100 : 0;
  const suffix = points ? " pt" : "%";
  const good = invert ? change < 0 : change > 0;
  const tone = points || Math.abs(change) < 0.05 ? "text-muted" : good ? "text-success" : "text-danger";
  return (
    <span className={`text-[12px] leading-[1.5] ${tone}`}>
      {change > 0 ? "+" : ""}
      {change.toFixed(1)}
      {suffix}
    </span>
  );
}

function SplitCard({ title, subtitle, items, total }) {
  return (
    <article className="flex min-w-0 flex-col gap-4 rounded-[20px] bg-white/80 p-6">
      <div>
        <h2 className="text-sm font-semibold leading-[1.5]">{title}</h2>
        <p className="text-[12px] leading-[1.5] text-black/50">{subtitle}</p>
      </div>
      <div className="flex h-3 w-full overflow-hidden rounded-full" role="img" aria-label={`${title}: ${items.map((item) => `${item.name} ${item.share}%`).join(", ")}`}>
        {items.map((item) => (
          <span key={item.name} style={{ width: `${item.share}%`, backgroundColor: item.color }} />
        ))}
      </div>
      <ul className="flex flex-col gap-3">
        {items.map((item) => (
          <li key={item.name} className="grid grid-cols-[minmax(88px,1fr)_auto_auto_52px] items-center gap-2 whitespace-nowrap text-[12px] leading-[1.5]">
            <span className="inline-flex min-w-0 items-center gap-2 font-medium text-subtle">
              <span className="size-2.5 shrink-0 rounded-full" style={{ backgroundColor: item.color }} />
              <span className="truncate">{item.name}</span>
            </span>
            <span className="text-ink">SAR {sar((total * item.share) / 100)}</span>
            <span className="w-10 text-right font-semibold text-ink">{item.share}%</span>
            <span className="text-right">
              <Delta now={item.share} before={item.prev} points />
            </span>
          </li>
        ))}
      </ul>
    </article>
  );
}

export default function SalesView({ period, periods, branch, search = "", openMenu, setOpenMenu, setPeriod, setBranch, menusRef }) {
  const [sort, setSort] = useState({ key: "sales", dir: "desc" });

  // Branch filter = that branch's share of the chain; period scales the month.
  const branchShare = branch === "All branches" ? 1 : (branches.find((item) => item.name === branch)?.share ?? 0) / 100;
  const scale = branchShare * (periodFactor[period] ?? 1);
  const net = NET_SALES * scale;
  const previousNet = PREVIOUS_NET * scale;

  const rows = useMemo(() => {
    const query = search.trim().toLowerCase();
    const list = products
      .map((item) => ({
        ...item,
        units: item.units * scale,
        prevUnits: item.prevUnits * scale,
        sales: item.units * item.price * scale,
      }))
      .filter((item) => !query || item.name.toLowerCase().includes(query) || item.category.toLowerCase().includes(query));
    const direction = sort.dir === "asc" ? 1 : -1;
    return list.sort((a, b) => {
      const key = sort.key === "change" ? (x) => x.units / x.prevUnits : (x) => x[sort.key];
      return (key(a) - key(b)) * direction;
    });
  }, [search, sort, scale]);

  function toggleSort(key) {
    setSort((current) => (current.key === key ? { key, dir: current.dir === "desc" ? "asc" : "desc" } : { key, dir: "desc" }));
  }

  function exportCsv() {
    const lines = [["Product", "Category", "Units sold", "Sales (SAR)", "Change vs previous"]];
    rows.forEach((item) => {
      lines.push([item.name, item.category, Math.round(item.units), Math.round(item.sales), `${(((item.units - item.prevUnits) / item.prevUnits) * 100).toFixed(1)}%`]);
    });
    const blob = new Blob([lines.map((line) => line.join(",")).join("\n")], { type: "text/csv" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "sales-by-product.csv";
    link.click();
    URL.revokeObjectURL(url);
  }

  const totalReturns = returns.refunded.value + returns.voided.value;
  const subtitle = `${period} · ${branch}`;

  const sortHead = (key, label, align = "text-right") => (
    <th className={`px-3 py-3 font-medium ${align}`}>
      <button type="button" onClick={() => toggleSort(key)} className="inline-flex items-center gap-1 hover:text-ink">
        {label}
        <span aria-hidden="true" className={sort.key === key ? "text-ink" : "text-line-strong"}>
          {sort.key === key && sort.dir === "asc" ? "▲" : "▼"}
        </span>
      </button>
    </th>
  );

  return (
    <div className="flex flex-col">
      <div ref={menusRef} className="flex flex-wrap items-center gap-4">
        <Menu
          open={openMenu === "period"}
          label={period}
          onToggle={() => setOpenMenu(openMenu === "period" ? null : "period")}
          options={periods}
          onSelect={(value) => {
            setPeriod(value);
            setOpenMenu(null);
          }}
        />
        <Menu
          open={openMenu === "branch"}
          label={branch}
          onToggle={() => setOpenMenu(openMenu === "branch" ? null : "branch")}
          options={branchOptions}
          onSelect={(value) => {
            setBranch(value);
            setOpenMenu(null);
          }}
        />
        <button type="button" onClick={exportCsv} className="ml-auto inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-[#F8F6F6] p-3 text-sm font-medium text-primary">
          Export Report
          <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none" />
        </button>
      </div>

      <section className="mt-6 grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { label: "Net Sales", value: `SAR ${sar(net)}`, delta: <Delta now={net} before={previousNet} /> },
          { label: "Invoices", value: count(43500 * scale), delta: <Delta now={43500} before={40200} /> },
          { label: "Average Invoice", value: `SAR ${(NET_SALES / 43500).toFixed(1)}`, delta: <Delta now={NET_SALES / 43500} before={PREVIOUS_NET / 40200} /> },
          { label: "Returns & Voids", value: `SAR ${sar(totalReturns * scale)}`, delta: <Delta now={returns.refunded.count + returns.voided.count} before={returns.refunded.prevCount + returns.voided.prevCount} invert /> },
        ].map((item) => (
          <article key={item.label} className="flex flex-col gap-1 rounded-[20px] bg-white/80 p-6">
            <p className="text-[12px] font-medium leading-[1.5] text-muted">{item.label}</p>
            <p className="text-[22px] font-semibold leading-[1.5] text-ink">{item.value}</p>
            <p className="text-[12px] leading-[1.5] text-ink">
              {item.delta} <span className="text-black/50">vs previous period</span>
            </p>
          </article>
        ))}
      </section>

      <section className="mt-6 grid grid-cols-1 items-start gap-6 md:grid-cols-2 xl:grid-cols-3">
        <SplitCard title="Sales by Channel" subtitle={subtitle} items={channels} total={net} />
        <SplitCard title="Sales by Payment Method" subtitle={subtitle} items={payments} total={net} />
        <SplitCard title="Sales by Category" subtitle={subtitle} items={categories} total={net} />
      </section>

      <section className="mt-6 grid grid-cols-1 items-start gap-6 xl:grid-cols-[1fr_320px]">
        <article className="flex min-w-0 flex-col gap-4 rounded-[20px] bg-white/80 p-6">
          <div>
            <h2 className="text-sm font-semibold leading-[1.5]">Products</h2>
            <p className="text-[12px] leading-[1.5] text-black/50">Ranked by sales · change in units sold vs previous period</p>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[620px] border-collapse text-[12px] leading-[1.5]">
              <thead>
                <tr className="border-b border-line text-left text-muted">
                  <th className="w-10 px-3 py-3 font-medium">#</th>
                  <th className="px-3 py-3 font-medium">Product</th>
                  <th className="px-3 py-3 font-medium">Category</th>
                  {sortHead("units", "Units Sold")}
                  {sortHead("sales", "Sales (SAR)")}
                  {sortHead("change", "Change")}
                </tr>
              </thead>
              <tbody>
                {rows.map((item, index) => (
                  <tr key={item.name} className="border-b border-line/70 last:border-0">
                    <td className="px-3 py-3 text-muted">{index + 1}</td>
                    <td className="px-3 py-3 font-medium text-ink">{item.name}</td>
                    <td className="px-3 py-3 text-subtle">{item.category}</td>
                    <td className="px-3 py-3 text-right text-ink">{count(item.units)}</td>
                    <td className="px-3 py-3 text-right text-ink">{sar(item.sales)}</td>
                    <td className="px-3 py-3 text-right">
                      <Delta now={item.units} before={item.prevUnits} />
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={6} className="px-3 py-8 text-center text-muted">No products match "{search}".</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </article>

        <article className="flex flex-col gap-4 rounded-[20px] bg-white/80 p-6">
          <div>
            <h2 className="text-sm font-semibold leading-[1.5]">Returns</h2>
            <p className="text-[12px] leading-[1.5] text-black/50">{subtitle}</p>
          </div>
          {[
            { label: "Refunded invoices", data: returns.refunded, note: "Deducted from gross sales" },
            { label: "Voided invoices", data: returns.voided, note: "Cancelled before payment" },
          ].map(({ label, data, note }) => (
            <div key={label} className="flex flex-col gap-1 rounded-xl border border-line p-4">
              <p className="text-[12px] font-medium leading-[1.5] text-muted">{label}</p>
              <p className="text-[20px] font-semibold leading-[1.5] text-ink">SAR {sar(data.value * scale)}</p>
              <p className="text-[12px] leading-[1.5] text-ink">
                {count(data.count * scale)} invoices · <Delta now={data.count} before={data.prevCount} invert />
              </p>
              <p className="text-[12px] leading-[1.5] text-black/50">{note}</p>
            </div>
          ))}
          <p className="text-[12px] leading-[1.5] text-black/50">
            Refunds are {((returns.refunded.value / NET_SALES) * 100).toFixed(1)}% of net sales.
          </p>
        </article>
      </section>
    </div>
  );
}
