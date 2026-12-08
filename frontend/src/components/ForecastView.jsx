import { useMemo } from "react";
import { Button, Card, Filter, KpiCard, Pill, Table, downloadCsv, td, tr, useToast } from "./kit";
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
      <path d={`${line(actualPoints)} L ${actualPoints[actualPoints.length - 1][0].toFixed(1)} ${CHART.top + innerH} L ${actualPoints[0][0].toFixed(1)} ${CHART.top + innerH} Z`} fill="#4280A7" opacity="0.08" />
      <path d={line(actualPoints)} fill="none" stroke="#173046" strokeWidth="2" />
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
  const [toast, showToast] = useToast();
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

  const busiest = [...next7].sort((a, b) => b.forecast - a.forecast).slice(0, 2);
  const payday = upcoming.find((day) => day.occasion?.toLowerCase().includes("payday"));
  const notes = [
    {
      title: "Prep & Kitchen",
      text: `Increase top-seller prep by ${pct((peak.forecast / avgNext7 - 1) * 100)} ahead of ${busiest.map((day) => weekday(day.date)).join(" & ")} peaks; next 7 days need stock for about SAR ${formatNumber(next7Total)} of sales.`,
    },
    {
      title: "Peak Staffing",
      text: `Plan about ${Math.ceil(peak.orders / ordersPerStaff)} staff on shift${branch === "All branches" ? " across branches" : ""} on ${weekday(peak.date)} ${shortDate(peak.date)} between 6:30 PM – 11:30 PM. ${weekday(quiet.date)} is the lightest day (${pct((quiet.forecast / avgNext7 - 1) * 100)}).`,
    },
    {
      title: "Supply Buffer",
      text: payday
        ? `${shortDate(payday.date)} is a payday period; place dairy & produce POs 24h earlier.`
        : upcoming.length
          ? `${[...new Set(upcoming.map((day) => day.occasion))].join(", ")} coming up (first on ${shortDate(upcoming[0].date)}); place dairy & produce POs 24h earlier.`
          : "No special occasions in the next 14 days; keep the usual order cycle.",
    },
  ];

  // Figma labels Thu/Fri as weekend peaks and the mid-week high as its own tag.
  const occasionTag = (day) => {
    if (day.occasion) return day.occasion.toLowerCase().includes("payday") ? "Payday Week" : day.occasion;
    const dow = day.date.getDay();
    if (dow === 4 || dow === 5) return "Weekend Peak";
    if (dow === 3) return "Mid-week Peak";
    return null;
  };

  function downloadForecast() {
    downloadCsv("sales-forecast.csv", [["Date", "Day", "Forecast Sales (SAR)", "Forecast Orders", "Occasion"], ...future.map((day) => [day.key, weekday(day.date), day.forecast, day.orders, occasionTag(day) ?? ""])]);
    showToast("Forecast exported successfully");
  }

  const changeSales = (tomorrow.forecast / avgLast7 - 1) * 100;
  const change7 = (next7Total / last7Total - 1) * 100;
  const dataUpTo = past[past.length - 1].date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="branch" value={branch} options={["All branches", ...branchNames]} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <p className="ml-auto text-[12px] leading-[1.5] text-muted">Data up to {dataUpTo}</p>
        <Button icon="download" onClick={downloadForecast}>
          Export Forecast
        </Button>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Tomorrow's Sales" prefix="SAR" value={formatNumber(tomorrow.forecast)} icon="cash" note={`${changeSales >= 0 ? "▲" : "▼"} ${Math.abs(changeSales).toFixed(1)}% vs weekly avg`} tone={changeSales >= 0 ? "up" : "down"} />
        <KpiCard label="Tomorrow's Orders" value={formatNumber(tomorrow.orders)} icon="box" note="Expected · all channels" />
        <KpiCard label="Next 7 Days" prefix="SAR" value={sar(next7Total)} icon="calendar" note={`${change7 >= 0 ? "▲" : "▼"} ${Math.abs(change7).toFixed(1)}% vs prior 7d`} tone={change7 >= 0 ? "up" : "down"} />
        <KpiCard label="Forecast Error (MAPE)" value={`${error.toFixed(1)}%`} icon="chart" note={`Last ${HISTORY_DAYS} days · ${error < 5 ? "high" : "good"} accuracy`} tone={error < 5 ? "up" : "warn"} />
      </section>

      <Card
        title="Actual vs Forecast"
        action={
          <div className="flex items-center gap-4 text-[12px] leading-4 text-muted">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-4 bg-primary" />
              Actual ({shortDate(past[0].date)} – {shortDate(past[past.length - 1].date)})
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-4 border-t-2 border-dashed border-secondary" />
              Forecast ({shortDate(future[0].date)} – {shortDate(future[future.length - 1].date)})
            </span>
          </div>
        }
      >
        <div className="overflow-x-auto">
          <ForecastChart days={days} />
        </div>
      </Card>

      <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(280px,1fr)_minmax(0,2fr)]">
        <Card title="Planning Notes">
          <ul className="flex flex-col gap-3">
            {notes.map((note) => (
              <li key={note.title} className="rounded-xl bg-secondary-soft/60 p-4">
                <p className="text-[12px] font-semibold leading-[1.5] text-primary">{note.title}</p>
                <p className="mt-1 text-[12px] leading-[1.5] text-subtle">{note.text}</p>
              </li>
            ))}
          </ul>
        </Card>
        <Card title={`Next ${FUTURE_DAYS} Days Forecast`}>
          <Table head={["Day", "Sales", "Orders", "Occasion"]} minWidth={480}>
            {future.map((day) => {
              const tag = occasionTag(day);
              return (
                <tr key={day.key} className={tr}>
                  <td className={`${td} font-medium`}>
                    {weekday(day.date)}, {shortDate(day.date)}
                  </td>
                  <td className={td}>SAR {formatNumber(day.forecast)}</td>
                  <td className={td}>{formatNumber(day.orders)}</td>
                  <td className={td}>{tag ? <Pill tone="info">{tag}</Pill> : <span className="text-muted">—</span>}</td>
                </tr>
              );
            })}
          </Table>
        </Card>
      </section>
      {toast}
    </div>
  );
}
