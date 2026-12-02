import { useMemo } from "react";
import Menu from "./Menu";
import { formatNumber, performanceRows } from "../dashboardData";

// Mock forecast until the backend model exists: each day is the branch's
// average day x weekday pattern x occasion effect. Past days get noise so the
// "actual vs forecast" line and the 28-day error have something real to show.

const HISTORY_DAYS = 28;
const FUTURE_DAYS = 14;

// Saudi week: Thu/Fri evenings are the busiest. Index = Date.getDay().
const weekdayFactor = [0.92, 0.88, 0.9, 0.97, 1.18, 1.25, 1.05];

// Approximate dates; the real list comes from the backend calendar later.
const occasions = [
  { from: "2026-02-18", to: "2026-03-19", label: "Ramadan", factor: 0.9 },
  { from: "2026-03-20", to: "2026-03-23", label: "Eid al-Fitr", factor: 1.35 },
  { from: "2026-05-26", to: "2026-05-29", label: "Eid al-Adha", factor: 1.3 },
  { from: "2026-09-23", to: "2026-09-23", label: "National Day", factor: 1.25 },
  { from: "2027-02-08", to: "2027-03-09", label: "Ramadan", factor: 0.9 },
  { from: "2027-02-22", to: "2027-02-22", label: "Founding Day", factor: 1.2 },
  { from: "2027-03-10", to: "2027-03-13", label: "Eid al-Fitr", factor: 1.35 },
];

const branchNames = performanceRows.map((row) => row.name);

function dayKey(date) {
  const y = date.getFullYear();
  const m = String(date.getMonth() + 1).padStart(2, "0");
  const d = String(date.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function addDays(date, days) {
  const next = new Date(date);
  next.setDate(next.getDate() + days);
  return next;
}

// Stable pseudo-random number in [-1, 1] so the mock does not jump on re-render.
function noise(text) {
  let hash = 2166136261;
  for (let i = 0; i < text.length; i += 1) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 16777619);
  }
  return ((hash >>> 0) % 2001) / 1000 - 1;
}

function occasionFor(date) {
  const key = dayKey(date);
  const found = occasions.find((item) => key >= item.from && key <= item.to);
  if (found) return found;
  // Government salaries land on the 27th; the next couple of days stay busy.
  const day = date.getDate();
  if (day === 27) return { label: "Payday", factor: 1.12 };
  if (day === 28 || day === 29) return { label: "After payday", factor: 1.06 };
  return null;
}

function buildDays(rows, today) {
  const days = [];
  for (let offset = -HISTORY_DAYS + 1; offset <= FUTURE_DAYS; offset += 1) {
    const date = addDays(today, offset);
    const key = dayKey(date);
    const occasion = occasionFor(date);
    const factor = weekdayFactor[date.getDay()] * (occasion?.factor ?? 1);
    let forecast = 0;
    let actual = 0;
    let orders = 0;
    for (const row of rows) {
      const expected = (row.salesSar / 30) * factor;
      const predicted = expected * (1 + 0.025 * noise(`f${key}${row.name}`));
      forecast += predicted;
      actual += expected * (1 + 0.08 * noise(`a${key}${row.name}`));
      orders += predicted / row.aov;
    }
    days.push({
      date,
      key,
      future: offset > 0,
      isToday: offset === 0,
      forecast: Math.round(forecast),
      actual: offset > 0 ? null : Math.round(actual),
      orders: Math.round(orders),
      occasion: occasion?.label ?? null,
    });
  }
  return days;
}

function shortDate(date) {
  return date.toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

function weekday(date) {
  return date.toLocaleDateString("en-US", { weekday: "short" });
}

function sar(value) {
  if (value >= 1000000) return `${(value / 1000000).toFixed(2)}M`;
  if (value >= 1000) return `${Math.round(value / 1000)}K`;
  return String(value);
}

function pct(value) {
  const sign = value > 0 ? "+" : "";
  return `${sign}${value.toFixed(1)}%`;
}

function Delta({ value, suffix }) {
  const positive = value >= 0;
  return (
    <span className="inline-flex items-center gap-2 text-[12px] leading-[1.5] text-ink">
      <span>
        <span className={positive ? "text-[#2B792E]" : "text-danger"}>{pct(value)}</span> {suffix}
      </span>
      <img src={positive ? "/figma/arrow-rise.svg" : "/figma/arrow-fall.svg"} alt="" className="size-4 max-w-none" />
    </span>
  );
}

const CHART = { width: 760, height: 240, top: 16, right: 12, bottom: 28, left: 44 };

function ForecastChart({ days }) {
  const max = Math.max(...days.map((day) => Math.max(day.forecast, day.actual ?? 0))) * 1.1;
  const innerW = CHART.width - CHART.left - CHART.right;
  const innerH = CHART.height - CHART.top - CHART.bottom;
  const x = (index) => CHART.left + (index / (days.length - 1)) * innerW;
  const y = (value) => CHART.top + (1 - value / max) * innerH;
  const line = (points) => points.map(([px, py], i) => `${i ? "L" : "M"} ${px.toFixed(1)} ${py.toFixed(1)}`).join(" ");

  const actualPoints = days.filter((day) => day.actual !== null).map((day) => [x(days.indexOf(day)), y(day.actual)]);
  const forecastPoints = days.map((day, index) => [x(index), y(day.forecast)]);
  const todayIndex = days.findIndex((day) => day.isToday);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((share) => share * max);

  return (
    <svg viewBox={`0 0 ${CHART.width} ${CHART.height}`} className="h-auto w-full min-w-[640px]" role="img" aria-label="Actual and forecast daily sales">
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={CHART.left} x2={CHART.width - CHART.right} y1={y(tick)} y2={y(tick)} stroke="#EEECEC" />
          <text x={CHART.left - 8} y={y(tick) + 4} textAnchor="end" fill="#6F6F6F" fontSize="11">{sar(tick)}</text>
        </g>
      ))}
      <rect x={x(todayIndex)} y={CHART.top} width={x(days.length - 1) - x(todayIndex)} height={innerH} fill="#4280A7" opacity="0.05" />
      <line x1={x(todayIndex)} x2={x(todayIndex)} y1={CHART.top} y2={CHART.top + innerH} stroke="#4280A7" strokeDasharray="3 3" />
      <text x={x(todayIndex) + 4} y={CHART.top + 10} fill="#4280A7" fontSize="11">Today</text>
      <path d={line(forecastPoints)} fill="none" stroke="#4280A7" strokeWidth="1.5" strokeDasharray="5 4" />
      <path d={line(actualPoints)} fill="none" stroke="#32607D" strokeWidth="2" />
      {days.map((day, index) =>
        index % 7 === 0 || index === days.length - 1 ? (
          <text key={day.key} x={x(index)} y={CHART.height - 6} textAnchor={index === days.length - 1 ? "end" : "middle"} fill="#6F6F6F" fontSize="11">
            {shortDate(day.date)}
          </text>
        ) : null,
      )}
    </svg>
  );
}

export default function ForecastView({ branch, openMenu, setOpenMenu, setBranch, menusRef }) {
  const today = useMemo(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  }, []);

  const days = useMemo(() => {
    const rows = branch === "All branches" ? performanceRows : performanceRows.filter((row) => row.name === branch);
    return buildDays(rows, today);
  }, [branch, today]);

  const past = days.filter((day) => !day.future);
  const future = days.filter((day) => day.future);
  const last7 = past.slice(-7);
  const avgLast7 = last7.reduce((sum, day) => sum + day.actual, 0) / last7.length;
  const tomorrow = future[0];
  const next7 = future.slice(0, 7);
  const next7Total = next7.reduce((sum, day) => sum + day.forecast, 0);
  const last7Total = last7.reduce((sum, day) => sum + day.actual, 0);
  const avgOrders7 = last7.reduce((sum, day) => sum + day.orders, 0) / last7.length;
  const error = past.reduce((sum, day) => sum + Math.abs(day.forecast - day.actual) / day.actual, 0) / past.length * 100;

  const peak = next7.reduce((best, day) => (day.forecast > best.forecast ? day : best), next7[0]);
  const quiet = next7.reduce((low, day) => (day.forecast < low.forecast ? day : low), next7[0]);
  const avgNext7 = next7Total / next7.length;
  const upcoming = future.filter((day) => day.occasion);
  const ordersPerStaff = 45;

  const notes = [
    {
      title: "Purchasing",
      text: `Next 7 days need stock for about SAR ${formatNumber(next7Total)} of sales (${pct((next7Total / last7Total - 1) * 100)} vs last week). Adjust the usual order by the same amount.`,
    },
    {
      title: "Staff",
      text: `Busiest day is ${weekday(peak.date)} ${shortDate(peak.date)} (${pct((peak.forecast / avgNext7 - 1) * 100)} vs the week's average): plan about ${Math.ceil(peak.orders / ordersPerStaff)} staff on shift${branch === "All branches" ? " across branches" : ""}.`,
    },
    {
      title: "Quiet day",
      text: `${weekday(quiet.date)} ${shortDate(quiet.date)} is the lightest day (${pct((quiet.forecast / avgNext7 - 1) * 100)}): a good day for a lighter shift, deep cleaning or training.`,
    },
    upcoming.length > 0 && {
      title: "Occasions",
      text: `${[...new Set(upcoming.map((day) => day.occasion))].join(", ")} in the next 14 days (first on ${shortDate(upcoming[0].date)}). Already included in the forecast.`,
    },
  ].filter(Boolean);

  function downloadForecast() {
    const lines = [["Date", "Day", "Forecast Sales (SAR)", "Forecast Orders", "Occasion"]];
    for (const day of future) lines.push([day.key, weekday(day.date), day.forecast, day.orders, day.occasion ?? ""]);
    const blob = new Blob([lines.map((line) => line.join(",")).join("\n")], { type: "text/csv;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "sales-forecast.csv";
    link.click();
    URL.revokeObjectURL(url);
  }

  const cards = [
    {
      label: "Tomorrow's Sales",
      value: `SAR ${formatNumber(tomorrow.forecast)}`,
      delta: <Delta value={(tomorrow.forecast / avgLast7 - 1) * 100} suffix="vs 7-day avg" />,
    },
    {
      label: "Tomorrow's Orders",
      value: formatNumber(tomorrow.orders),
      delta: <Delta value={(tomorrow.orders / avgOrders7 - 1) * 100} suffix="vs 7-day avg" />,
    },
    {
      label: "Next 7 Days",
      value: `SAR ${formatNumber(next7Total)}`,
      delta: <Delta value={(next7Total / last7Total - 1) * 100} suffix="vs last 7 days" />,
    },
    {
      label: "Average Error",
      value: `±${error.toFixed(1)}%`,
      delta: <span className="text-[12px] leading-[1.5] text-black/50">Forecast vs actual, last {HISTORY_DAYS} days</span>,
    },
  ];

  return (
    <div className="flex flex-col">
      <div ref={menusRef} className="flex flex-wrap items-center gap-4">
        <Menu
          open={openMenu === "branch"}
          label={branch}
          onToggle={() => setOpenMenu(openMenu === "branch" ? null : "branch")}
          options={["All branches", ...branchNames]}
          onSelect={(value) => {
            setBranch(value);
            setOpenMenu(null);
          }}
        />
        <p className="text-[12px] leading-[1.5] text-black/50">Based on past sales, weekdays and seasons</p>
        <button type="button" onClick={downloadForecast} className="ml-auto inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-[#F8F6F6] p-3 text-sm font-medium text-primary">
          Export Forecast
          <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none" />
        </button>
      </div>

      <section className="mt-6 grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((card, index) => (
          <article key={card.label} className={`flex flex-col gap-2 rounded-[20px] border-[0.2px] border-[#E2DFDF] px-4 py-6 ${index % 2 === 0 ? "bg-[#E3ECF2]" : "bg-[#ECF2F6]"}`}>
            <p className="text-sm font-medium leading-[1.5] text-ink">{card.label}</p>
            <p className="whitespace-nowrap text-[clamp(18px,1.5vw,24px)] font-semibold leading-[1.5]">{card.value}</p>
            {card.delta}
          </article>
        ))}
      </section>

      <article className="mt-6 rounded-[20px] bg-white/80 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="text-sm font-semibold leading-[1.5]">Actual vs Forecast Sales</h2>
          <div className="flex items-center gap-4 text-[12px] leading-4 text-ink">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-4 bg-[#32607D]" />
              Actual
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-4 border-t-2 border-dashed border-[#4280A7]" />
              Forecast
            </span>
          </div>
        </div>
        <div className="mt-4 overflow-x-auto">
          <ForecastChart days={days} />
        </div>
      </article>

      <section className="mt-6 grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,723fr)_minmax(280px,421fr)]">
        <article className="min-w-0 rounded-[20px] bg-white/80 p-6">
          <h2 className="text-sm font-semibold leading-[1.5]">Next {FUTURE_DAYS} Days</h2>
          <div className="mt-4 overflow-x-auto">
            <table className="w-full min-w-[520px] border-separate border-spacing-0 text-left text-sm">
              <thead>
                <tr className="text-[12px] font-medium text-black/50">
                  <th className="h-10 border-b border-[#E2DFDF] pr-3 font-medium">Date</th>
                  <th className="h-10 border-b border-[#E2DFDF] px-3 font-medium">Forecast Sales (SAR)</th>
                  <th className="h-10 border-b border-[#E2DFDF] px-3 font-medium">Forecast Orders</th>
                  <th className="h-10 border-b border-[#E2DFDF] px-3 font-medium">Occasion</th>
                </tr>
              </thead>
              <tbody>
                {future.map((day) => (
                  <tr key={day.key} className={day.date.getDay() === 4 || day.date.getDay() === 5 ? "bg-[#F6F9FB]" : ""}>
                    <td className="h-11 border-b border-[#F0EEEE] pr-3 font-medium">
                      {weekday(day.date)}, {shortDate(day.date)}
                    </td>
                    <td className="h-11 border-b border-[#F0EEEE] px-3">{formatNumber(day.forecast)}</td>
                    <td className="h-11 border-b border-[#F0EEEE] px-3">{formatNumber(day.orders)}</td>
                    <td className="h-11 border-b border-[#F0EEEE] px-3">
                      {day.occasion ? (
                        <span className="rounded-lg bg-[#FFF5E6] px-2 py-0.5 text-[12px] text-[#BF7200]">{day.occasion}</span>
                      ) : (
                        <span className="text-black/30">-</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </article>

        <article className="flex min-w-0 flex-col gap-4 rounded-[20px] bg-white/80 p-6">
          <h2 className="text-sm font-semibold leading-[1.5]">Planning Notes</h2>
          <ul className="flex flex-col gap-3">
            {notes.map((note) => (
              <li key={note.title} className="rounded-xl border border-[#E2DFDF] p-4">
                <p className="text-[12px] font-semibold leading-[1.5] text-primary">{note.title}</p>
                <p className="mt-1 text-sm leading-[1.5] text-[#4E505A]">{note.text}</p>
              </li>
            ))}
          </ul>
        </article>
      </section>
    </div>
  );
}
