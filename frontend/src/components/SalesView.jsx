import { useEffect, useMemo, useState } from "react";
import Menu from "./Menu";
import { useBranches } from "../branches";
import { branches as mockBranches, withShares } from "../dashboardData";
import { AllItemsView, ItemDrawer, ShareBar, scaleItems } from "./SalesItems";
import { smoothPath, useWidth } from "./kit";

const LOADING_MS = 600; // mock fetch time, so the skeleton shows on each filter change

// Mock data until the client sends real POS data. Every name below (channels,
// payment methods, categories, items) is data, not layout, so a different
// sector (any business with a point of sale) only changes this block.
const NET_SALES = 5040000; // same total as Overview / Financials
const ORDERS = 43500; // same as Overview "Total Orders"
const DISCOUNT_RATE = 0.0461; // discounts as a share of net sales
const RETURN_RATE = 0.0096; // returns as a share of net sales

const periodFactor = {
  "This Month": 1,
  "Last Month": 0.89,
  "This Quarter": 2.86,
  "Last Quarter": 2.71,
  "Year to Date (YTD)": 10.6,
  "Last Year": 11.4,
  "Custom Range": 1,
};

// Change of each KPI against the comparison period, in %.
const compareOptions = {
  "vs Last Month": { label: "vs last month", gross: 8.5, net: 8.2, orders: 5.1, ticket: 2.9, discounts: 3.4, returns: 0.8 },
  "vs Last Year": { label: "vs last year", gross: 12.4, net: 12, orders: 8.2, ticket: 3.5, discounts: -1.2, returns: 2.1 },
  "No comparison": null,
};

const channels = [
  { name: "Dine-in", share: 41, color: "#284D64" }, // Figma ring colour (its legend dot says #173046; kept equal to the ring)
  { name: "Takeaway", share: 19, color: "#4280A7" },
  { name: "Delivery", share: 14, color: "#C4D8E4" },
  { name: "Delivery Apps", share: 26, color: "#E7B0BA" },
];

const payments = [
  { name: "Mada", share: 46 },
  { name: "Visa / Mastercard", share: 27 },
  { name: "Cash", share: 14 },
  { name: "Apple Pay", share: 9 },
  { name: "STC Pay", share: 4 },
];

const categories = [
  { name: "Burgers", share: 26 },
  { name: "Mains", share: 22 },
  { name: "Grills", share: 19 },
  { name: "Wraps & Sandwiches", share: 14 },
  { name: "Beverages", share: 12 },
  { name: "Desserts", share: 7 },
];

// Last month's net sales per branch, for the "vs Last Mo" column.
const branchPrevious = { "Jeddah 01": 2015000, "Riyadh 02": 1460000, "Dammam 01": 887000, "Riyadh 01": 531000 };

// Relative order volume per hour (Nov 2026), and which daypart it belongs to.
const hours = [
  { label: "10a", value: 22, part: "Breakfast" },
  { label: "12p", value: 38, part: "Lunch" },
  { label: "2p", value: 56, part: "Lunch" },
  { label: "4p", value: 40, part: "Lunch" },
  { label: "6p", value: 64, part: "Dinner" },
  { label: "8p", value: 92, part: "Dinner" },
  { label: "10p", value: 100, part: "Dinner" },
  { label: "12a", value: 42, part: "Late Night" },
];
const dayparts = [
  { name: "Breakfast", share: 12 },
  { name: "Lunch", share: 34 },
  { name: "Dinner", share: 42 },
  { name: "Late Night", share: 12 },
];

// Daily shape of the month: weekend (Thu-Sat) peaks plus a slow rise.
const DAYS = 30;
const dayWeights = Array.from({ length: DAYS }, (_, index) => {
  const weekday = index % 7; // Nov 1 2026 is a Sunday
  const weekend = weekday === 4 || weekday === 5 || weekday === 6 ? 0.18 : 0;
  return 0.85 + index * 0.008 + weekend + Math.sin(index * 1.7) * 0.05;
});
const weightSum = dayWeights.reduce((sum, value) => sum + value, 0);
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

const channelOptions = ["All Channels", ...channels.map((item) => item.name)];
const exportOptions = ["Export as PDF Report", "Export as Excel (.xlsx)", "Export as CSV"];

const BLUE = "#4280A7";
const TRACK = "#E3ECF2";

function money(value) {
  return Math.round(value).toLocaleString("en-US");
}

function short(value) {
  if (value >= 1000000) return `${(value / 1000000).toFixed(2)}M`;
  if (value >= 1000) return `${Math.round(value / 1000)}K`;
  return `${Math.round(value)}`;
}

// Hugeicons trade-up / trade-down (MIT): the 16px icon before each change in Figma.
const TRADE = {
  up: "M20 13V8H15 M20 8L15 13C14.1174 13.8826 13.6762 14.3238 13.1346 14.3726C13.045 14.3807 12.955 14.3807 12.8654 14.3726C12.3238 14.3238 11.8826 13.8826 11 13C10.1174 12.1174 9.67615 11.6762 9.13457 11.6274C9.04504 11.6193 8.95496 11.6193 8.86543 11.6274C8.32385 11.6762 7.88256 12.1174 7 13L4 16",
  down: "M20 11V16H15 M20 16L15 11C14.1174 10.1174 13.6762 9.67615 13.1346 9.62737C13.045 9.6193 12.955 9.6193 12.8654 9.62737C12.3238 9.67615 11.8826 10.1174 11 11C10.1174 11.8826 9.67615 12.3238 9.13457 12.3726C9.04504 12.3807 8.95496 12.3807 8.86543 12.3726C8.32385 12.3238 7.88256 11.8826 7 11L4 8",
};

function Arrow({ up }) {
  return (
    <svg viewBox="0 0 24 24" className="size-4 shrink-0" aria-hidden="true">
      <path d={up ? TRADE.up : TRADE.down} fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

// invert = a rise is bad (discounts, returns)
function Change({ value, invert = false, label, note }) {
  const good = invert ? value < 0 : value > 0;
  return (
    <p className="flex flex-wrap items-center gap-1.5 text-[12px] leading-[1.5] text-muted">
      <span className={`inline-flex items-center gap-1.5 font-medium ${good ? "text-success" : "text-danger"}`}>
        <Arrow up={value > 0} />
        {Math.abs(value).toFixed(1)}%
      </span>
      {label}
      {note && <span>· {note}</span>}
    </p>
  );
}

function Card({ title, subtitle, action, children, className = "" }) {
  return (
    <article className={`flex min-w-0 flex-col gap-4 rounded-[20px] bg-white/80 p-6 ${className}`}>
      {(title || action) && (
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold leading-[1.5] text-ink">{title}</h2>
            {subtitle && <p className="text-[12px] leading-[1.5] text-muted">{subtitle}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </article>
  );
}

function BarList({ rows, total, active, onPick }) {
  return (
    <ul className="flex flex-col gap-3">
      {rows.map((row) => {
        const selected = active === row.name;
        const dim = active && !selected;
        return (
          <li key={row.name}>
            <button
              type="button"
              onClick={onPick ? () => onPick(row.name) : undefined}
              disabled={!onPick}
              aria-pressed={onPick ? selected : undefined}
              className={`grid w-full grid-cols-[1fr_auto_40px] items-end gap-x-3 gap-y-1.5 text-left text-[14px] leading-[1.5] ${onPick ? "cursor-pointer" : "cursor-default"} ${dim ? "opacity-45" : ""}`}
            >
              <span className={`col-span-3 text-ink ${selected ? "font-semibold" : ""}`}>{row.name}</span>
              <span className="h-1.5 w-full max-w-[300px] overflow-hidden rounded-full" style={{ backgroundColor: TRACK }}>
                <span className="block h-full rounded-full" style={{ width: `${(row.share / rows[0].share) * 100}%`, backgroundColor: BLUE }} />
              </span>
              <span className="whitespace-nowrap text-ink">{money((total * row.share) / 100)} SAR</span>
              <span className="text-right text-muted">{row.share}%</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

function TrendChart({ series, unit }) {
  const [hover, setHover] = useState(null);
  const [ref, W] = useWidth(640);
  const H = 290;
  const pad = { top: 8, right: 8, bottom: 30, left: 48 };
  const max = Math.max(...series);
  const step = 10 ** Math.floor(Math.log10(max / 4));
  const tick = Math.ceil(max / 4 / step) * step;
  const top = tick * 4;
  const x = (index) => pad.left + (index / (series.length - 1)) * (W - pad.left - pad.right);
  const y = (value) => pad.top + (1 - value / top) * (H - pad.top - pad.bottom);
  const line = smoothPath(series.map((value, index) => [x(index), y(value)]));
  const fill = `${line} L ${x(series.length - 1)} ${y(0)} L ${x(0)} ${y(0)} Z`;

  function onMove(event) {
    const box = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - box.left) / box.width) * W;
    const index = Math.round(((px - pad.left) / (W - pad.left - pad.right)) * (series.length - 1));
    setHover(Math.min(series.length - 1, Math.max(0, index)));
  }

  const tipLeft = hover === null ? 0 : (x(hover) / W) * 100;
  return (
    <div ref={ref} className="relative">
      <svg width="100%" height={H} viewBox={`0 0 ${W} ${H}`} className="block" onMouseMove={onMove} onMouseLeave={() => setHover(null)} role="img" aria-label={`Daily ${unit} for November 2026`}>
        <defs>
          <linearGradient id="salesTrendFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={BLUE} stopOpacity="0.08" />
            <stop offset="100%" stopColor={BLUE} stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, 1, 2, 3, 4].map((index) => (
          <g key={index}>
            <line x1={pad.left} x2={W - pad.right} y1={Math.round(y(tick * index)) + 0.5} y2={Math.round(y(tick * index)) + 0.5} stroke="#E2DFDF" strokeDasharray="4 4" />
            <text x={pad.left - 8} y={y(tick * index) + 4} textAnchor="end" fontSize="12" fill="#6F6F6F">
              {index === 0 ? "0" : short(tick * index)}
            </text>
          </g>
        ))}
        {[0, 7, 14, 21, 28].map((index) => (
          <text key={index} x={x(index)} y={H - 8} textAnchor="middle" fontSize="12" fill="#6F6F6F">
            Nov {index + 1}
          </text>
        ))}
        <path d={fill} fill="url(#salesTrendFill)" />
        <path d={line} fill="none" stroke={BLUE} strokeWidth="1.6" strokeLinejoin="round" />
        {hover !== null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={pad.top} y2={y(0)} stroke="#C8C9CC" strokeDasharray="3 3" />
            <circle cx={x(hover)} cy={y(series[hover])} r="5" fill="#fff" stroke={BLUE} strokeWidth="2" />
          </g>
        )}
      </svg>
      {hover !== null && (
        <div
          className="pointer-events-none absolute top-0 -translate-x-1/2 rounded-lg bg-white px-3 py-1.5 text-[12px] leading-[1.5] shadow-[0_4px_16px_rgba(38,38,38,0.12)]"
          style={{ left: `${Math.min(88, Math.max(12, tipLeft))}%` }}
        >
          <p className="text-muted">
            {WEEKDAYS[hover % 7]}, Nov {hover + 1}
          </p>
          <p className="font-semibold text-ink">{unit === "sales" ? `SAR ${money(series[hover])}` : `${money(series[hover])} orders`}</p>
        </div>
      )}
    </div>
  );
}

function Donut({ rows, total, active, onPick }) {
  const [hover, setHover] = useState(null);
  // Figma: 170px ring, 24px thick, 4px gaps, segments with 4px rounded corners.
  const size = 170;
  const stroke = 24;
  const r = size / 2 - stroke / 2; // middle of the ring, for the % badge
  const gap = 4;
  const corner = 4;
  const R = size / 2;
  const point = (radius, angle) => `${(R + radius * Math.cos(angle)).toFixed(2)} ${(R + radius * Math.sin(angle)).toFixed(2)}`;
  // Ring segment shrunk by the corner size; a stroke of the same colour adds it back with round joins.
  function sector(start, end) {
    const outer = R - corner;
    const inner = R - stroke + corner;
    const half = gap / 2 + corner;
    const [s1, e1, s2, e2] = [start + half / outer, end - half / outer, start + half / inner, end - half / inner];
    const large = e1 - s1 > Math.PI ? 1 : 0;
    return `M ${point(outer, s1)} A ${outer} ${outer} 0 ${large} 1 ${point(outer, e1)} L ${point(inner, e2)} A ${inner} ${inner} 0 ${large} 0 ${point(inner, s2)} Z`;
  }
  let offset = 0;
  const focus = rows.find((row) => row.name === (hover ?? active)) ?? rows[rows.length - 1];
  const focusStart = rows.slice(0, rows.indexOf(focus)).reduce((sum, row) => sum + row.share, 0);
  const angle = ((focusStart + focus.share / 2) / 100) * 2 * Math.PI - Math.PI / 2;
  return (
    <div className="relative mx-auto" style={{ width: size, height: size }}>
      <svg viewBox={`0 0 ${size} ${size}`} className="size-full -rotate-90" role="img" aria-label={rows.map((row) => `${row.name} ${row.share}%`).join(", ")}>
        {rows.map((row) => {
          const start = (offset / 100) * 2 * Math.PI;
          const end = ((offset + row.share) / 100) * 2 * Math.PI;
          const color = row.color;
          const segment = (
            <path
              key={row.name}
              d={sector(start, end)}
              fill={color}
              stroke={color}
              strokeWidth={corner * 2}
              strokeLinejoin="round"
              opacity={active && active !== row.name ? 0.35 : 1}
              className="cursor-pointer"
              onMouseEnter={() => setHover(row.name)}
              onMouseLeave={() => setHover(null)}
              onClick={() => onPick(row.name)}
            />
          );
          offset += row.share;
          return segment;
        })}
      </svg>
      <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-[12px] leading-[1.5] text-muted">Net Sales</span>
        <span className="text-sm font-semibold leading-[1.5] text-ink">{short(total)} SAR</span>
      </div>
      <span
        className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 rounded-full bg-primary px-2 py-0.5 text-[11px] font-semibold leading-[1.5] text-white"
        style={{ left: size / 2 + Math.cos(angle) * (r + 6), top: size / 2 + Math.sin(angle) * (r + 6) }}
      >
        {focus.share}%
      </span>
    </div>
  );
}

function Bone({ className = "" }) {
  return <span className={`block animate-pulse rounded-md bg-[#E4E7EB] ${className}`} />;
}

function SalesSkeleton() {
  return (
    <div className="flex flex-col" aria-busy="true" aria-label="Loading sales">
      <section className="mt-6 grid grid-cols-1 gap-x-6 gap-y-5 bg-white sm:grid-cols-2 xl:grid-cols-3">
        {Array.from({ length: 6 }, (_, index) => (
          <div key={index} className="flex flex-col gap-3 p-5">
            <div className="flex items-center justify-between">
              <Bone className="h-3 w-24" />
              <Bone className="size-5" />
            </div>
            <Bone className="h-7 w-40" />
            <Bone className="h-3 w-32" />
          </div>
        ))}
      </section>
      <section className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-[1.65fr_1fr]">
        <article className="flex flex-col gap-4 rounded-[20px] bg-white/80 p-6">
          <Bone className="h-3 w-28" />
          <Bone className="h-[200px] w-full rounded-xl" />
        </article>
        <article className="flex flex-col gap-4 rounded-[20px] bg-white/80 p-6">
          <Bone className="h-3 w-24" />
          <Bone className="mx-auto size-[150px] rounded-full" />
          <Bone className="h-3 w-full" />
          <Bone className="h-3 w-2/3" />
        </article>
      </section>
      <article className="mt-6 flex flex-col gap-5 rounded-[20px] bg-white/80 p-6">
        <Bone className="h-3 w-32" />
        {Array.from({ length: 4 }, (_, index) => (
          <div key={index} className="grid grid-cols-[2fr_1fr_1fr_2fr_1fr] gap-4">
            {Array.from({ length: 5 }, (__, cell) => (
              <Bone key={cell} className="h-3" />
            ))}
          </div>
        ))}
      </article>
    </div>
  );
}

function EmptyState({ branch, period }) {
  return (
    <section className="mt-6 flex min-h-[420px] flex-col items-center justify-center gap-2 rounded-[20px] bg-white/80 p-10 text-center">
      <span className="mb-2 flex size-12 items-center justify-center rounded-full bg-[#EEF2F5]" aria-hidden="true">
        <svg viewBox="0 0 24 24" className="size-6 text-subtle">
          <path d="M4 19V5 M4 19H20 M8 15V11 M12 15V8 M16 15V12" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
        </svg>
      </span>
      <h2 className="text-base font-semibold leading-[1.5] text-ink">No sales recorded for this period</h2>
      <p className="max-w-[420px] text-[12px] leading-[1.5] text-muted">
        No POS transactions were received for {branch === "All branches" ? "any branch" : branch} during {period}. Check branch POS sync status or adjust your selected date range.
      </p>
    </section>
  );
}

function download(name, type, content) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

export default function SalesView({ period, periods, branch, search = "", openMenu, setOpenMenu, setPeriod, setBranch, menusRef }) {
  const { names, figures } = useBranches();
  const branchOptions = ["All branches", ...names];
  const branches = withShares(figures(mockBranches));
  const [compare, setCompare] = useState("vs Last Month");
  const [channel, setChannel] = useState("All Channels");
  const [category, setCategory] = useState(null);
  const [metric, setMetric] = useState("sales");
  const [daypart, setDaypart] = useState("Dinner");
  const [view, setView] = useState("dashboard"); // or "all" = All Items page
  const [openItem, setOpenItem] = useState(null);
  const [loading, setLoading] = useState(true);
  const [toast, setToast] = useState("");

  // Mock request: every filter change "fetches" again and shows the skeleton.
  useEffect(() => {
    setLoading(true);
    const timer = setTimeout(() => setLoading(false), LOADING_MS);
    return () => clearTimeout(timer);
  }, [period, branch, channel, category, compare]);

  // Mock: "Custom Range" has no date picker yet, so it returns no sales.
  const noData = period === "Custom Range";

  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(() => setToast(""), 3000);
    return () => clearTimeout(timer);
  }, [toast]);

  // Branch = that branch's share of the chain; period scales the month;
  // channel and category filters keep only their share of sales.
  const branchShare = branch === "All branches" ? 1 : (branches.find((item) => item.name === branch)?.share ?? 0) / 100;
  const channelShare = channel === "All Channels" ? 1 : channels.find((item) => item.name === channel).share / 100;
  const categoryShare = category ? categories.find((item) => item.name === category).share / 100 : 1;
  const scale = branchShare * (periodFactor[period] ?? 1);
  const filterScale = scale * channelShare * categoryShare;

  const net = NET_SALES * filterScale;
  const discounts = net * DISCOUNT_RATE;
  const returnsValue = net * RETURN_RATE;
  const gross = net + discounts + returnsValue;
  const orders = ORDERS * filterScale;
  const ticket = orders ? net / orders : 0;
  const deltas = compareOptions[compare];

  const kpis = [
    { label: "Gross Sales", value: money(gross), unit: "SAR", key: "gross" },
    { label: "Net Sales", value: money(net), unit: "SAR", key: "net" },
    { label: "Orders", value: money(orders), key: "orders" },
    { label: "Avg Ticket", value: ticket.toFixed(1), unit: "SAR", key: "ticket" },
    { label: "Discounts", value: money(discounts), unit: "SAR", key: "discounts", invert: true, note: `${(DISCOUNT_RATE * 100).toFixed(1)}% of sales` },
    { label: "Returns", value: money(returnsValue), unit: "SAR", key: "returns", invert: true, note: `${(RETURN_RATE * 100).toFixed(1)}% of sales` },
  ];

  const trend = useMemo(() => {
    const total = metric === "sales" ? net : orders;
    return dayWeights.map((weight) => (total / (periodFactor[period] ?? 1)) * (weight / weightSum));
  }, [metric, net, orders, period]);

  // Breakdown by branch ignores the branch filter (it compares branches).
  const allOrders = branches.reduce((sum, item) => sum + item.orders, 0);
  const branchRows = branches.map((item) => {
    const sales = NET_SALES * (item.share / 100) * (periodFactor[period] ?? 1) * channelShare * categoryShare;
    const branchOrders = ORDERS * (item.orders / allOrders) * (periodFactor[period] ?? 1) * channelShare * categoryShare;
    return {
      name: item.name,
      sales,
      share: item.share,
      orders: branchOrders,
      ticket: sales / branchOrders,
      change: ((item.sales - branchPrevious[item.mockName]) / branchPrevious[item.mockName]) * 100,
      selected: branch === item.name,
    };
  });

  const itemRows = useMemo(() => {
    const query = search.trim().toLowerCase();
    return scaleItems(scale * channelShare)
      .filter((item) => !category || item.category === category)
      .filter((item) => !query || item.name.toLowerCase().includes(query) || item.category.toLowerCase().includes(query))
      .sort((a, b) => b.sales - a.sales);
  }, [search, category, scale, channelShare]);
  const visibleItems = itemRows.slice(0, 5);
  const itemsTotal = NET_SALES * scale * channelShare;
  const maxShare = itemRows.length ? (itemRows[0].sales / itemsTotal) * 100 : 1;

  function toggleMenu(name) {
    setOpenMenu(openMenu === name ? null : name);
  }

  function exportReport(option) {
    setOpenMenu(null);
    if (option === "Export as PDF Report") {
      window.print();
      setToast("Sales report ready to save as PDF");
      return;
    }
    exportItems(itemRows, option === "Export as CSV" ? "csv" : "xls");
  }

  function exportItems(list, format) {
    const header = ["Item", "Category", "Units Sold", "Net Sales (SAR)", "Share of Sales", "Avg Price (SAR)", deltas ? deltas.label : "Change"];
    const lines = list.map((item) => [item.name, item.category, Math.round(item.units), Math.round(item.sales), `${((item.sales / itemsTotal) * 100).toFixed(1)}%`, item.price.toFixed(1), `${item.change.toFixed(1)}%`]);
    if (format === "csv") {
      download("sales-report.csv", "text/csv", [header, ...lines].map((line) => line.map((cell) => `"${cell}"`).join(",")).join("\n"));
    } else {
      // An HTML table saved as .xls opens directly in Excel.
      const cells = (line, tag) => `<tr>${line.map((cell) => `<${tag}>${cell}</${tag}>`).join("")}</tr>`;
      download("sales-report.xls", "application/vnd.ms-excel", `<table>${cells(header, "th")}${lines.map((line) => cells(line, "td")).join("")}</table>`);
    }
    setToast("Sales report exported successfully");
  }

  const filters = [
    channel !== "All Channels" && { label: `Channel: ${channel}`, clear: () => setChannel("All Channels") },
    category && { label: `Category: ${category}`, clear: () => setCategory(null) },
  ].filter(Boolean);

  const overlays = (
    <>
      {openItem && <ItemDrawer item={openItem} branches={branches} channels={channels} dayWeights={dayWeights} onClose={() => setOpenItem(null)} />}
      {toast && (
        <div role="status" className="fixed bottom-6 right-6 z-40 inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-[12px] font-medium leading-[1.5] text-white shadow-lg">
          <span className="size-2 rounded-full bg-[#4ADE80]" aria-hidden="true" />
          {toast}
        </div>
      )}
    </>
  );

  if (view === "all") {
    return (
      <div ref={menusRef}>
        <AllItemsView
          rows={scaleItems(scale * channelShare)}
          total={itemsTotal}
          categories={categories.map((item) => item.name)}
          onBack={() => setView("dashboard")}
          onOpenItem={setOpenItem}
          onExport={(list) => exportItems(list, "csv")}
          openMenu={openMenu}
          setOpenMenu={setOpenMenu}
        />
        {overlays}
      </div>
    );
  }

  return (
    <div className="flex flex-col">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Menu open={openMenu === "period"} label={period} onToggle={() => toggleMenu("period")} options={periods} onSelect={(value) => { setPeriod(value); setOpenMenu(null); }} />
        <div className="relative">
          <button
            type="button"
            onClick={() => toggleMenu("compare")}
            aria-expanded={openMenu === "compare"}
            className="inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-white px-3 text-sm font-medium leading-[1.5] text-primary"
          >
            <span aria-hidden="true" className="text-lg leading-none">+</span>
            Compare: {compare}
          </button>
          {openMenu === "compare" && (
            <ul className="absolute left-0 top-[52px] z-30 w-max min-w-full rounded-xl bg-white py-2 shadow-[0_8px_24px_rgba(38,38,38,0.08)]">
              {Object.keys(compareOptions).map((option) => (
                <li key={option}>
                  <button type="button" onClick={() => { setCompare(option); setOpenMenu(null); }} className="block w-full whitespace-nowrap px-4 py-2.5 text-left text-sm leading-[1.5] text-subtle hover:bg-[#F6F6F6]">
                    {option}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <Menu open={openMenu === "branch"} label={branch} onToggle={() => toggleMenu("branch")} options={branchOptions} onSelect={(value) => { setBranch(value); setOpenMenu(null); }} />
        <Menu open={openMenu === "channel"} label={channel} onToggle={() => toggleMenu("channel")} options={channelOptions} onSelect={(value) => { setChannel(value); setOpenMenu(null); }} />

        <div className="ml-auto flex items-center gap-3">
          <span className="inline-flex items-center gap-1.5 rounded-lg bg-white/80 px-2.5 py-1.5 text-[12px] leading-[1.5] text-muted">
            <span className="size-2 rounded-full bg-success" aria-hidden="true" />
            Last POS sync: 5 mins ago
          </span>
          <div className="relative">
            <button
              type="button"
              onClick={() => toggleMenu("export")}
              aria-expanded={openMenu === "export"}
              className="inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-[#F8F6F6] p-3 text-sm font-medium text-primary"
            >
              Export
              <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none" />
            </button>
            {openMenu === "export" && (
              <ul className="absolute right-0 top-[52px] z-30 w-max rounded-xl bg-white py-2 shadow-[0_8px_24px_rgba(38,38,38,0.08)]">
                {exportOptions.map((option) => (
                  <li key={option}>
                    <button type="button" onClick={() => exportReport(option)} className="block w-full whitespace-nowrap px-4 py-2.5 text-left text-sm leading-[1.5] text-subtle hover:bg-[#F6F6F6]">
                      {option}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </div>

      {filters.length > 0 && (
        <div className="mt-3 flex flex-wrap items-center gap-2 text-[12px] leading-[1.5]">
          <span className="text-muted">Filtered by:</span>
          {filters.map((filter) => (
            <span key={filter.label} className="inline-flex items-center gap-1 rounded-md bg-secondary-soft px-2 py-1 font-medium text-primary">
              {filter.label}
              <button type="button" onClick={filter.clear} aria-label={`Remove ${filter.label}`} className="leading-none text-primary/70 hover:text-primary">
                ×
              </button>
            </span>
          ))}
          <button type="button" onClick={() => { setChannel("All Channels"); setCategory(null); }} className="font-medium text-secondary hover:underline">
            Clear all
          </button>
        </div>
      )}

      {loading ? (
        <SalesSkeleton />
      ) : noData ? (
        <EmptyState branch={branch} period={period} />
      ) : (
      <>
      {/* Figma: one white block with square corners; each KPI has 20px padding and 12px gaps. */}
      <section className="mt-6 grid grid-cols-1 gap-x-6 gap-y-5 bg-white sm:grid-cols-2 xl:grid-cols-3">
        {kpis.map((kpi) => (
          <div key={kpi.label} className="flex flex-col gap-3 p-5">
            <p className="text-sm font-medium leading-[1.5] text-ink">{kpi.label}</p>
            <p className="text-[24px] font-semibold leading-[1.5] text-ink">
              {kpi.value}
              {kpi.unit && <span className="ml-1.5 text-[12px] font-medium text-muted">{kpi.unit}</span>}
            </p>
            {deltas && <Change value={deltas[kpi.key]} invert={kpi.invert} label={deltas.label} note={kpi.note} />}
          </div>
        ))}
      </section>

      <section className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-[1.65fr_1fr]">
        <Card
          title="Sales Trend"
          subtitle={`Daily ${metric === "sales" ? "net sales (SAR)" : "orders"} · Nov 2026`}
          action={
            <div className="flex gap-1" role="group" aria-label="Trend metric">
              {[["sales", "Sales"], ["orders", "Orders"]].map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  onClick={() => setMetric(key)}
                  aria-pressed={metric === key}
                  className={`rounded-lg border px-3 py-1 text-[12px] font-medium leading-[1.5] ${metric === key ? "border-line bg-[#F1F1F1] text-ink" : "border-line bg-white text-subtle"}`}
                >
                  {label}
                </button>
              ))}
            </div>
          }
        >
          <TrendChart series={trend} unit={metric} />
        </Card>

        <Card title="By Channel">
          <Donut rows={channels} total={NET_SALES * scale * categoryShare} active={channel === "All Channels" ? null : channel} onPick={(name) => setChannel(channel === name ? "All Channels" : name)} />
          <ul className="flex flex-col gap-2.5">
            {channels.map((row) => (
              <li key={row.name}>
                <button
                  type="button"
                  onClick={() => setChannel(channel === row.name ? "All Channels" : row.name)}
                  aria-pressed={channel === row.name}
                  className={`grid w-full grid-cols-[1fr_auto_40px] items-center gap-3 text-left text-[14px] leading-[1.5] ${channel !== "All Channels" && channel !== row.name ? "opacity-45" : ""}`}
                >
                  <span className="inline-flex items-center gap-2 text-ink">
                    <span className="size-2.5 rounded-full" style={{ backgroundColor: row.color }} />
                    {row.name}
                  </span>
                  <span className="text-ink">{money((NET_SALES * scale * categoryShare * row.share) / 100)} SAR</span>
                  <span className="text-right text-muted">{row.share}%</span>
                </button>
              </li>
            ))}
          </ul>
        </Card>
      </section>

      <section className="mt-6 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card title="By Payment Method">
          <BarList rows={payments} total={net} />
        </Card>
        <Card title="By Category">
          <BarList rows={categories} total={NET_SALES * scale * channelShare} active={category} onPick={(name) => setCategory(category === name ? null : name)} />
        </Card>
      </section>

      <section className="mt-6 grid grid-cols-1 gap-8 rounded-[20px] bg-white/80 p-6 xl:grid-cols-[1.2fr_1fr]">
        <div className="min-w-0">
          <h2 className="text-sm font-semibold leading-[1.5] text-ink">Branch Sales Breakdown</h2>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[520px] border-collapse text-left text-[12px] leading-[1.5]">
              <thead>
                <tr className="border-b border-line text-muted">
                  <th className="py-2.5 pr-3 font-medium">Branch</th>
                  <th className="px-3 py-2.5 font-medium">Net Sales</th>
                  <th className="px-3 py-2.5 font-medium">% Share</th>
                  <th className="px-3 py-2.5 font-medium">Orders</th>
                  <th className="px-3 py-2.5 font-medium">Avg Ticket</th>
                  <th className="py-2.5 pl-3 font-medium">vs Last Mo</th>
                </tr>
              </thead>
              <tbody>
                {branchRows.map((row) => (
                  <tr key={row.name} className={`border-b border-line/70 last:border-0 ${row.selected ? "bg-secondary-soft/60" : ""}`}>
                    <td className="h-[55px] py-2 pr-3 font-medium text-ink">{row.name}</td>
                    <td className="h-[55px] px-3 py-2 text-ink">{money(row.sales)} SAR</td>
                    <td className="h-[55px] px-3 py-2 text-ink">{row.share.toFixed(1)}%</td>
                    <td className="h-[55px] px-3 py-2 text-ink">{money(row.orders)}</td>
                    <td className="h-[55px] px-3 py-2 text-ink">{row.ticket.toFixed(1)} SAR</td>
                    <td className="h-[55px] py-2 pl-3">
                      <span className={`inline-block rounded-full px-2.5 py-0.5 font-medium ${row.change >= 0 ? "bg-success-soft text-success" : "bg-danger text-white"}`}>
                        {row.change > 0 ? "+" : ""}
                        {row.change.toFixed(1)}%
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="flex min-w-0 flex-col">
          <h2 className="text-sm font-semibold leading-[1.5] text-ink">Peak Hours &amp; Dayparting</h2>
          <div className="mt-4 flex h-[150px] items-end justify-between gap-2" role="img" aria-label={`Orders by hour, ${daypart} highlighted`}>
            {hours.map((hour) => (
              <div key={hour.label} className="flex h-full flex-1 flex-col items-center justify-end gap-1.5">
                <span
                  className="w-full max-w-[22px] rounded-t-[4px] transition-colors"
                  style={{ height: `${hour.value}%`, backgroundColor: hour.part === daypart ? "#173046" : BLUE }}
                />
                <span className="text-[11px] leading-none text-muted">{hour.label}</span>
              </div>
            ))}
          </div>
          <div className="mt-4 flex flex-wrap gap-2">
            {dayparts.map((part) => (
              <button
                key={part.name}
                type="button"
                onClick={() => setDaypart(part.name)}
                aria-pressed={daypart === part.name}
                className={`rounded-full px-3 py-1 text-[12px] font-medium leading-[1.5] ${daypart === part.name ? "bg-primary text-white" : "bg-secondary-soft text-primary"}`}
              >
                {part.name} {part.share}%
              </button>
            ))}
          </div>
        </div>
      </section>

      <Card
        className="mt-6"
        title="Top Selling Items"
        action={
          <button type="button" onClick={() => setView("all")} className="text-[12px] font-medium leading-[1.5] text-secondary hover:underline">
            View All Items
          </button>
        }
      >
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] border-collapse text-left text-[12px] leading-[1.5]">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="py-2.5 pr-3 font-medium">Item</th>
                <th className="px-3 py-2.5 font-medium">Units Sold</th>
                <th className="px-3 py-2.5 font-medium">Net Sales (SAR)</th>
                <th className="px-3 py-2.5 font-medium">Share of Sales</th>
                <th className="px-3 py-2.5 font-medium">Avg Price (SAR)</th>
                <th className="py-2.5 pl-3 font-medium">{deltas ? compare : "Change"}</th>
              </tr>
            </thead>
            <tbody>
              {visibleItems.map((item, index) => {
                const share = (item.sales / itemsTotal) * 100;
                return (
                  <tr key={item.name} onClick={() => setOpenItem(item)} className="cursor-pointer border-b border-line/70 last:border-0 hover:bg-[#F6F6F6]">
                    <td className="h-[55px] whitespace-nowrap py-1.5 pr-3">
                      <button type="button" onClick={(event) => { event.stopPropagation(); setOpenItem(item); }} className="text-left text-[14px] font-semibold text-ink hover:underline">
                        {index + 1}. {item.name}
                      </button>
                      <p className="text-muted">{item.category}</p>
                    </td>
                    <td className="h-[55px] px-3 py-2 text-[14px] text-ink">{money(item.units)}</td>
                    <td className="h-[55px] px-3 py-2 text-[14px] text-ink">{money(item.sales)}</td>
                    <td className="h-[55px] px-3 py-2">
                      <ShareBar share={share} max={maxShare} />
                    </td>
                    <td className="h-[55px] px-3 py-2 text-[14px] text-ink">{item.price.toFixed(1)}</td>
                    <td className={`h-[55px] py-2 pl-3 text-[14px] font-medium ${item.change >= 0 ? "text-success" : "text-danger"}`}>
                      {item.change > 0 ? "+" : ""}
                      {item.change.toFixed(1)}%
                    </td>
                  </tr>
                );
              })}
              {visibleItems.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-muted">
                    No items match{search ? ` "${search}"` : " these filters"}.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>
      </>
      )}

      {overlays}
    </div>
  );
}
