import { Card, Filter, KpiCard, Pill, Table, td, tr } from "./kit";
import { useBranches } from "../branches";
import { formatNumber, performanceRows } from "../dashboardData";

// Mock forecast matching the Figma "Forecast" frame until the backend model exists.
// Numbers are for all branches; a single branch is scaled by its share of sales.

const next14 = [
  { day: "Sun, Nov 1", sales: 111814, orders: 1159, occasion: "Payday Week" },
  { day: "Mon, Nov 2", sales: 116420, orders: 1204 },
  { day: "Tue, Nov 3", sales: 121900, orders: 1265 },
  { day: "Wed, Nov 4", sales: 134500, orders: 1390, occasion: "Mid-week Peak" },
  { day: "Thu, Nov 5", sales: 152800, orders: 1580, occasion: "Weekend Peak" },
  { day: "Fri, Nov 6", sales: 141230, orders: 1462, occasion: "Weekend Peak" },
  { day: "Sat, Nov 7", sales: 99426, orders: 1031 },
  { day: "Sun, Nov 8", sales: 104650, orders: 1086 },
  { day: "Mon, Nov 9", sales: 108300, orders: 1122 },
  { day: "Tue, Nov 10", sales: 113750, orders: 1178 },
  { day: "Wed, Nov 11", sales: 127900, orders: 1323, occasion: "Mid-week Peak" },
  { day: "Thu, Nov 12", sales: 147600, orders: 1526, occasion: "Weekend Peak" },
  { day: "Fri, Nov 13", sales: 143100, orders: 1481, occasion: "Weekend Peak" },
  { day: "Sat, Nov 14", sales: 101200, orders: 1049 },
];

// Chart points (SAR K): actual Oct 11–31, then forecast Nov 1–14 starting from the last actual point.
const actualSeries = [96, 108, 100, 115, 112, 122, 118, 124];
const forecastSeries = [124, 119, 129, 135, 131, 133];

const notes = [
  { title: "Prep & Kitchen", text: "Increase Wagyu patty & brioche bun prep by +22% ahead of Thursday & Friday evening peaks." },
  { title: "Peak Staffing", text: "Schedule +2 line cooks for Riyadh 01 & Riyadh 02 between 8:30 PM – 11:30 PM." },
  { title: "Supply Buffer", text: "Nov 1–3 coincides with payday weekend; place dairy & produce POs 24h earlier." },
];

function ForecastChart() {
  const W = 1000;
  const H = 240;
  const min = 60;
  const max = 150;
  const points = [...actualSeries, ...forecastSeries.slice(1)];
  const split = actualSeries.length - 1;
  const x = (index) => (index / (points.length - 1)) * W;
  const y = (value) => ((max - value) / (max - min)) * H;
  const path = (from, to) => points.slice(from, to + 1).map((value, i) => `${i ? "L" : "M"}${x(from + i).toFixed(1)} ${y(value).toFixed(1)}`).join(" ");

  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-[240px] w-full" role="img" aria-label="Actual sales Oct 11–31 and forecast Nov 1–14">
      {[0.25, 0.5, 0.75].map((share) => (
        <line key={share} x1="0" x2={W} y1={H * share} y2={H * share} stroke="#E2DFDF" strokeDasharray="6 6" vectorEffect="non-scaling-stroke" />
      ))}
      <path d={`${path(0, split)} L${x(split)} ${H} L0 ${H} Z`} fill="#E3ECF2" opacity="0.6" />
      <line x1={x(split)} x2={x(split)} y1="0" y2={H} stroke="#D9D9D9" vectorEffect="non-scaling-stroke" />
      <path d={path(split, points.length - 1)} fill="none" stroke="#4280A7" strokeWidth="2" strokeDasharray="6 5" vectorEffect="non-scaling-stroke" />
      <path d={path(0, split)} fill="none" stroke="#173046" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export default function ForecastView({ branch, openMenu, setOpenMenu, setBranch, menusRef }) {
  const { names, figures, records } = useBranches();
  const branchRows = figures(performanceRows);
  const row = branchRows.find((item) => item.name === branch);
  const share = row ? row.salesSar / branchRows.reduce((sum, item) => sum + item.salesSar, 0) : 1;
  const days = next14.map((day) => ({ ...day, sales: Math.round(day.sales * share), orders: Math.round(day.orders * share) }));
  const next7 = days.slice(0, 7).reduce((sum, day) => sum + day.sales, 0);

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="branch" value={branch} options={["All branches", ...names]} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <p className="ml-auto text-[12px] leading-[1.5] text-muted">Data up to 31 Oct 2026</p>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Tomorrow's Sales" prefix="SAR" value={formatNumber(days[0].sales)} icon="file-dollar" note={<><span className="text-danger">▼ 11.4%</span> vs weekly avg</>} />
        <KpiCard label="Tomorrow's Orders" value={formatNumber(days[0].orders)} icon="layers-01" note="Expected · all channels" />
        <KpiCard label="Next 7 Days" prefix="SAR" value={`${(next7 / 1000).toFixed(2)}K`} icon="calendar-03" note={<><span className="text-success">▲ 3.4%</span> vs prior 7d</>} />
        <KpiCard label="Forecast Error (MAPE)" value="4.6%" icon="chart-analysis" note={<><span className="text-success">Last 28 days</span> · high accuracy</>} />
      </section>

      <Card
        title="Actual vs Forecast"
        action={
          <div className="flex items-center gap-4 text-[12px] leading-4 text-muted">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-0.5 w-3 bg-primary" />
              Actual (Oct 11–31)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="w-3 border-t-2 border-dashed border-secondary" />
              Forecast (Nov 1–14)
            </span>
          </div>
        }
      >
        <ForecastChart />
      </Card>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[minmax(280px,1fr)_minmax(0,2fr)]">
        <Card title="Planning Notes">
          <ul className="flex flex-col gap-3">
            {records(notes).map((note) => (
              <li key={note.title} className="rounded-xl bg-secondary-soft/60 p-4">
                <p className="text-[12px] font-semibold leading-[1.5] text-primary">{note.title}</p>
                <p className="mt-1 text-[12px] leading-[1.5] text-subtle">{note.text}</p>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Next 14 Days Forecast" bodyClassName="flex flex-1 flex-col">
          <div className="relative min-h-[260px] flex-1">
            <div className="absolute inset-0 overflow-y-auto">
              <Table head={["Day", "Sales", "Orders", "Occasion"]} minWidth={480}>
                {days.map((day) => (
                  <tr key={day.day} className={tr}>
                    <td className={`${td} whitespace-nowrap`}>{day.day}</td>
                    <td className={`${td} whitespace-nowrap`}>SAR {formatNumber(day.sales)}</td>
                    <td className={td}>{formatNumber(day.orders)}</td>
                    <td className={td}>{day.occasion ? <Pill tone="neutral">{day.occasion}</Pill> : <span className="text-muted">–</span>}</td>
                  </tr>
                ))}
              </Table>
            </div>
          </div>
        </Card>
      </section>
    </div>
  );
}
