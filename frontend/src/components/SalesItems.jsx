import { useEffect, useMemo, useState } from "react";
import Menu from "./Menu";
import { branches } from "../dashboardData";

// Mock menu items until the client sends real POS data.
// units / prevUnits for the whole chain in one month; price in SAR.
export const items = [
  { name: "Double Beef Burger", category: "Burgers", price: 65, units: 6420, prevUnits: 5710 },
  { name: "Mixed Grill Platter", category: "Grills", price: 120, units: 3260, prevUnits: 3100 },
  { name: "Chicken Kabsa", category: "Mains", price: 69, units: 5180, prevUnits: 4800 },
  { name: "Chicken Shawarma Wrap", category: "Wraps & Sandwiches", price: 32, units: 7940, prevUnits: 7690 },
  { name: "Iced Spanish Latte", category: "Beverages", price: 24, units: 9210, prevUnits: 9460 },
  { name: "Classic Cheeseburger", category: "Burgers", price: 45, units: 5050, prevUnits: 4920 },
  { name: "Lamb Mandi", category: "Mains", price: 78, units: 2870, prevUnits: 2990 },
  { name: "Chicken Tikka Skewers", category: "Grills", price: 58, units: 3340, prevUnits: 3020 },
  { name: "Pistachio Kunafa", category: "Desserts", price: 27, units: 4400, prevUnits: 3900 },
  { name: "Falafel Wrap", category: "Wraps & Sandwiches", price: 18, units: 6100, prevUnits: 6350 },
  { name: "Crispy Chicken Wrap", category: "Wraps & Sandwiches", price: 32, units: 7840, prevUnits: 7380 },
  { name: "Truffle Wagyu Slider", category: "Burgers", price: 85, units: 1460, prevUnits: 1340 },
  { name: "Grilled Salmon Bowl", category: "Mains", price: 95, units: 1120, prevUnits: 1150 },
  { name: "Fresh Mint Lemonade", category: "Beverages", price: 18, units: 8990, prevUnits: 8400 },
  { name: "Classic Caesar Salad", category: "Mains", price: 36, units: 680, prevUnits: 730 },
  { name: "Mushroom Swiss Burger", category: "Burgers", price: 52, units: 2310, prevUnits: 2280 },
  { name: "Shish Tawook Plate", category: "Grills", price: 54, units: 2940, prevUnits: 2700 },
  { name: "Cold Brew Coffee", category: "Beverages", price: 22, units: 3650, prevUnits: 3310 },
  { name: "Molten Chocolate Cake", category: "Desserts", price: 32, units: 1380, prevUnits: 1460 },
  { name: "Saffron Rice Pudding", category: "Desserts", price: 19, units: 760, prevUnits: 820 },
  { name: "Halloumi Sandwich", category: "Wraps & Sandwiches", price: 26, units: 2050, prevUnits: 2190 },
];

// Menu engineering: popularity (units) and value (price) against the menu
// average. Star = both high, Plowhorse = popular but cheap, Puzzle = valuable
// but rarely ordered, Dog = both low.
const avgUnits = items.reduce((sum, item) => sum + item.units, 0) / items.length;
const avgPrice = items.reduce((sum, item) => sum + item.price, 0) / items.length;

export function menuTag(item) {
  const popular = item.units >= avgUnits;
  const valuable = item.price >= avgPrice;
  if (popular && valuable) return "Star";
  if (popular) return "Plowhorse";
  if (valuable) return "Puzzle";
  return "Dog";
}

const tagStyle = {
  Star: "bg-success-soft text-success",
  Plowhorse: "bg-secondary-soft text-secondary",
  Puzzle: "bg-warning-soft text-warning",
  Dog: "bg-[#FDECEE] text-danger",
};

export function MenuTag({ item }) {
  const tag = menuTag(item);
  return <span className={`inline-block rounded-full px-2.5 py-0.5 text-[12px] font-medium leading-[1.5] ${tagStyle[tag]}`}>{tag}</span>;
}

const BLUE = "#4280A7";
const TRACK = "#E3ECF2";
const PAGE_SIZE = 7;

const sorts = {
  "Highest Net Sales": (a, b) => b.sales - a.sales,
  "Most Units Sold": (a, b) => b.units - a.units,
  "Biggest Growth": (a, b) => b.change - a.change,
  "Biggest Decline": (a, b) => a.change - b.change,
  "Name A–Z": (a, b) => a.name.localeCompare(b.name),
};

function money(value) {
  return Math.round(value).toLocaleString("en-US");
}

export function ShareBar({ share, max }) {
  return (
    <span className="inline-flex items-center gap-3 text-ink">
      <span className="h-1.5 w-[110px] overflow-hidden rounded-full" style={{ backgroundColor: TRACK }}>
        <span className="block h-full rounded-full" style={{ width: `${Math.min(100, (share / max) * 100)}%`, backgroundColor: BLUE }} />
      </span>
      {share.toFixed(1)}%
    </span>
  );
}

export function scaleItems(factor) {
  return items.map((item) => ({
    ...item,
    units: item.units * factor,
    sales: item.units * item.price * factor,
    change: ((item.units - item.prevUnits) / item.prevUnits) * 100,
  }));
}

// rows = scaled items, total = net sales they are a share of.
export function AllItemsView({ rows, total, categories, onBack, onOpenItem, onExport, openMenu, setOpenMenu }) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("All Categories");
  const [sort, setSort] = useState("Highest Net Sales");
  const [page, setPage] = useState(1);

  const list = useMemo(() => {
    const text = query.trim().toLowerCase();
    return rows
      .filter((item) => category === "All Categories" || item.category === category)
      .filter((item) => !text || item.name.toLowerCase().includes(text) || item.category.toLowerCase().includes(text))
      .sort(sorts[sort]);
  }, [rows, query, category, sort]);

  useEffect(() => setPage(1), [query, category, sort]);

  const pages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
  const visible = list.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const maxShare = Math.max(...rows.map((item) => item.sales / total)) * 100;
  const toggle = (name) => setOpenMenu(openMenu === name ? null : name);

  return (
    <div className="flex flex-col">
      <nav aria-label="Breadcrumb" className="text-[12px] leading-[1.5] text-muted">
        <button type="button" onClick={onBack} className="font-medium text-secondary hover:underline">
          Sales
        </button>
        <span className="mx-1.5">/</span>
        <span className="text-ink">All Items</span>
      </nav>

      <div className="mt-4 flex flex-wrap items-center gap-3">
        <label className="flex h-11 w-full items-center gap-2 rounded-xl border border-line bg-white px-3 sm:w-[240px]">
          <img src="/figma/search.svg" alt="" className="size-4" />
          <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search menu items..." className="w-full bg-transparent text-sm outline-none placeholder:text-muted" />
        </label>
        <Menu open={openMenu === "items-category"} label={category} onToggle={() => toggle("items-category")} options={["All Categories", ...categories]} onSelect={(value) => { setCategory(value); setOpenMenu(null); }} />
        <Menu open={openMenu === "items-sort"} label={`Sort: ${sort}`} onToggle={() => toggle("items-sort")} options={Object.keys(sorts)} onSelect={(value) => { setSort(value); setOpenMenu(null); }} />
        <button type="button" onClick={() => onExport(list)} className="ml-auto inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-[#F8F6F6] p-3 text-sm font-medium text-primary">
          Export
          <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none" />
        </button>
      </div>

      <article className="mt-6 rounded-[20px] bg-white/80 p-6">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[860px] border-collapse text-left text-[12px] leading-[1.5]">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="w-10 py-2.5 pr-3 font-medium">#</th>
                <th className="px-3 py-2.5 font-medium">Item &amp; Category</th>
                <th className="px-3 py-2.5 font-medium">Units Sold</th>
                <th className="px-3 py-2.5 font-medium">Net Sales</th>
                <th className="px-3 py-2.5 font-medium">Share of Sales</th>
                <th className="px-3 py-2.5 font-medium">Avg Price</th>
                <th className="px-3 py-2.5 font-medium">vs Last Mo</th>
                <th className="py-2.5 pl-3 font-medium">Menu Tag</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((item, index) => (
                <tr key={item.name} onClick={() => onOpenItem(item)} className="cursor-pointer border-b border-line/70 last:border-0 hover:bg-[#F6F6F6]">
                  <td className="h-[55px] py-2 pr-3 text-muted">{(page - 1) * PAGE_SIZE + index + 1}</td>
                  <td className="h-[55px] px-3 py-2">
                    <button type="button" onClick={(event) => { event.stopPropagation(); onOpenItem(item); }} className="text-left font-semibold text-ink hover:underline">
                      {item.name}
                    </button>
                    <p className="mt-0.5 text-muted">{item.category}</p>
                  </td>
                  <td className="h-[55px] px-3 py-2 text-ink">{money(item.units)}</td>
                  <td className="h-[55px] px-3 py-2 text-ink">{money(item.sales)} SAR</td>
                  <td className="h-[55px] px-3 py-2">
                    <ShareBar share={(item.sales / total) * 100} max={maxShare} />
                  </td>
                  <td className="h-[55px] px-3 py-2 text-ink">{item.price.toFixed(1)} SAR</td>
                  <td className={`h-[55px] px-3 py-2 font-medium ${item.change >= 0 ? "text-success" : "text-danger"}`}>
                    {item.change > 0 ? "+" : ""}
                    {item.change.toFixed(1)}%
                  </td>
                  <td className="h-[55px] py-2 pl-3">
                    <MenuTag item={item} />
                  </td>
                </tr>
              ))}
              {visible.length === 0 && (
                <tr>
                  <td colSpan={8} className="py-10 text-center text-muted">
                    No items match your search.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 text-[12px] leading-[1.5] text-muted">
          <span>
            Showing {list.length ? (page - 1) * PAGE_SIZE + 1 : 0}–{Math.min(page * PAGE_SIZE, list.length)} of {list.length} items
          </span>
          <div className="flex items-center gap-1">
            <button type="button" disabled={page === 1} onClick={() => setPage(page - 1)} className="rounded-lg px-2.5 py-1 font-medium text-subtle hover:bg-[#F1F1F1] disabled:opacity-40">
              Prev
            </button>
            {Array.from({ length: pages }, (_, index) => index + 1).map((number) => (
              <button
                key={number}
                type="button"
                onClick={() => setPage(number)}
                aria-current={page === number ? "page" : undefined}
                className={`size-7 rounded-full font-medium ${page === number ? "bg-primary text-white" : "text-subtle hover:bg-[#F1F1F1]"}`}
              >
                {number}
              </button>
            ))}
            <button type="button" disabled={page === pages} onClick={() => setPage(page + 1)} className="rounded-lg px-2.5 py-1 font-medium text-subtle hover:bg-[#F1F1F1] disabled:opacity-40">
              Next
            </button>
          </div>
        </div>
      </article>
    </div>
  );
}

// Daily shape of one item's month, seeded by its name so it stays stable.
function itemDays(item, weights) {
  const seed = [...item.name].reduce((sum, char) => sum + char.charCodeAt(0), 0);
  const raw = weights.map((weight, index) => weight * (1 + Math.sin(seed + index * 0.9) * 0.08) * (1 + (item.change / 100) * (index / weights.length)));
  const sum = raw.reduce((total, value) => total + value, 0);
  return raw.map((value) => (item.sales * value) / sum);
}

function MiniTrend({ series }) {
  const W = 560;
  const H = 150;
  const pad = 14;
  const max = Math.max(...series) * 1.1;
  const min = Math.min(...series) * 0.85;
  const x = (index) => pad + (index / (series.length - 1)) * (W - pad * 2);
  const y = (value) => pad + (1 - (value - min) / (max - min)) * (H - pad * 2);
  const line = series.map((value, index) => `${index ? "L" : "M"} ${x(index).toFixed(1)} ${y(value).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Daily sales for November 2026">
      {[0.25, 0.5, 0.75].map((ratio) => (
        <line key={ratio} x1={pad} x2={W - pad} y1={H * ratio} y2={H * ratio} stroke="#EEF0F2" />
      ))}
      <path d={line} fill="none" stroke="#173046" strokeWidth="1.8" strokeLinejoin="round" />
      {series.map((value, index) =>
        index % 7 === 0 || index === series.length - 1 ? <circle key={index} cx={x(index)} cy={y(value)} r="3.5" fill="#173046" /> : null,
      )}
    </svg>
  );
}

// Each item leans a little differently across channels; shares stay at 100%.
function itemChannels(item, channels) {
  const seed = [...item.name].reduce((sum, char) => sum + char.charCodeAt(0), 0);
  const raw = channels.map((channel, index) => channel.share * (1 + Math.sin(seed * (index + 1)) * 0.25));
  const sum = raw.reduce((total, value) => total + value, 0);
  const shares = raw.map((value) => Math.round((value / sum) * 100));
  shares[0] += 100 - shares.reduce((total, value) => total + value, 0); // rounding leftovers
  return channels.map((channel, index) => ({ name: channel.name, share: shares[index] })).sort((a, b) => b.share - a.share);
}

export function ItemDrawer({ item, channels, dayWeights, onClose }) {
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const days = itemDays(item, dayWeights);
  const branchRows = [...branches].sort((a, b) => b.share - a.share);

  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button type="button" aria-label="Close item details" onClick={onClose} className="absolute inset-0 bg-[#3C4A5A]/40" />
      <aside role="dialog" aria-modal="true" aria-label={`${item.name} performance`} className="relative flex h-full w-full max-w-[640px] flex-col gap-4 overflow-y-auto bg-white p-6 shadow-[-8px_0_24px_rgba(38,38,38,0.08)]">
        <div className="flex items-center gap-2">
          <h2 className="text-base font-semibold leading-[1.5] text-ink">{item.name}</h2>
          <span className="rounded-full bg-secondary-soft px-2 py-0.5 text-[11px] font-medium leading-[1.5] text-secondary">{item.category}</span>
          <MenuTag item={item} />
          <button type="button" onClick={onClose} aria-label="Close" className="ml-auto rounded-lg p-1 hover:bg-[#F1F1F1]">
            <img src="/figma/close.svg" alt="" className="size-5" />
          </button>
        </div>

        <div className="grid grid-cols-3 gap-3">
          {[
            ["Net Sales", `${money(item.sales)} SAR`],
            ["Units Sold", money(item.units)],
            ["Avg Price", `${item.price.toFixed(1)} SAR`],
          ].map(([label, value]) => (
            <div key={label} className="rounded-xl bg-[#EEF2F5] p-3">
              <p className="text-[12px] leading-[1.5] text-muted">{label}</p>
              <p className="text-sm font-semibold leading-[1.5] text-ink">{value}</p>
            </div>
          ))}
        </div>

        <section className="rounded-xl border border-line p-4">
          <h3 className="text-[12px] font-semibold leading-[1.5] text-ink">Daily Sales Trend (Nov 2026)</h3>
          <div className="mt-2">
            <MiniTrend series={days} />
          </div>
        </section>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <section className="rounded-xl border border-line p-4">
            <h3 className="text-[12px] font-semibold leading-[1.5] text-ink">Sales by Branch</h3>
            <ul className="mt-2 flex flex-col gap-2 text-[12px] leading-[1.5]">
              {branchRows.map((branch) => (
                <li key={branch.name} className="flex justify-between gap-3">
                  <span className="text-subtle">{branch.name}</span>
                  <span className="font-medium text-ink">{branch.share}%</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="rounded-xl border border-line p-4">
            <h3 className="text-[12px] font-semibold leading-[1.5] text-ink">Sales by Channel</h3>
            <ul className="mt-2 flex flex-col gap-2 text-[12px] leading-[1.5]">
              {itemChannels(item, channels).map((channel) => (
                <li key={channel.name} className="flex justify-between gap-3">
                  <span className="text-subtle">{channel.name}</span>
                  <span className="font-medium text-ink">{channel.share}%</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </aside>
    </div>
  );
}
