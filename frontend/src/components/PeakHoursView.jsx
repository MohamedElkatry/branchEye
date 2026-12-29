import { useState } from "react";
import { useBranches } from "../branches";
import { Bars, Button, Card, Filter, KpiCard, Legend, Pill, Table, branchFull, downloadCsv, tdLg, tr, useToast } from "./kit";

const td = `${tdLg} whitespace-nowrap`;

// Mock data until POS hourly data arrives.
const HOURS = ["12", "13", "14", "15", "16", "17", "18", "19", "20", "21", "22", "23", "00", "01"];
const DAYS = ["Sat", "Sun", "Mon", "Tue", "Wed", "Thu", "Fri"];
// Orders per hour (0-100 intensity); Thu/Fri evenings are the peak.
const heat = [
  [30, 38, 42, 34, 30, 40, 58, 72, 88, 92, 84, 60, 36, 20],
  [26, 32, 36, 30, 28, 36, 52, 66, 80, 84, 74, 50, 30, 16],
  [24, 30, 34, 28, 26, 34, 50, 64, 78, 82, 70, 46, 26, 14],
  [24, 30, 34, 28, 26, 34, 50, 64, 76, 80, 70, 46, 26, 14],
  [28, 34, 38, 30, 28, 38, 56, 70, 86, 90, 80, 56, 32, 18],
  [34, 42, 46, 38, 34, 46, 66, 82, 98, 100, 94, 72, 46, 28],
  [36, 46, 50, 40, 36, 48, 64, 80, 96, 98, 92, 70, 48, 30],
];
const SHADES = ["#E3ECF2", "#C4D8E4", "#8DB3CC", "#4280A7", "#25506F", "#173046"];
const shade = (value) => SHADES[Math.min(SHADES.length - 1, Math.floor((value / 101) * SHADES.length))];

const byHour = [
  { label: "12p", values: [52, 46] },
  { label: "2p", values: [78, 70] },
  { label: "4p", values: [56, 50] },
  { label: "6p", values: [96, 84] },
  { label: "8p", values: [150, 128] },
  { label: "9p", values: [172, 150] },
  { label: "10p", values: [140, 126] },
  { label: "12a", values: [72, 66] },
];

const comparison = [
  { branch: "Riyadh 01", peak: "9:00 – 10:00 PM", orders: 342, prep: 12.8, staff: 11, rec: "Add 2 Staff" },
  { branch: "Jeddah 01", peak: "9:30 – 10:30 PM", orders: 298, prep: 10.2, staff: 12, rec: "Optimal" },
  { branch: "Riyadh 02", peak: "8:30 – 9:30 PM", orders: 274, prep: 11.9, staff: 9, rec: "Add 2 Staff" },
  { branch: "Dammam 01", peak: "9:00 – 10:00 PM", orders: 216, prep: 9.8, staff: 10, rec: "Optimal" },
];

const dayOptions = ["All Days", "Weekdays", "Weekends", ...DAYS];

export default function PeakHoursView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const { names, figures } = useBranches();
  const branchOptions = ["All branches", ...names];
  const [day, setDay] = useState("All Days");
  const [toast, showToast] = useToast();

  const dayVisible = (name) =>
    day === "All Days" || day === name || (day === "Weekends" && (name === "Thu" || name === "Fri")) || (day === "Weekdays" && name !== "Thu" && name !== "Fri");
  const rows = figures(comparison, "branch").filter((row) => branch === "All branches" || row.branch === branch);

  function exportCsv() {
    downloadCsv("peak-hours.csv", [["Day", ...HOURS], ...DAYS.map((name, index) => [name, ...heat[index]])]);
    showToast("Peak hours report exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="day" value={day} options={dayOptions} onChange={setDay} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Button icon="download" onClick={exportCsv} className="ml-auto">
          Export
        </Button>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Busiest Hour" value="9 – 10 PM" icon="loader-circle" note="14.2% of daily orders" />
        <KpiCard label="Busiest Day" value="Thursday" icon="calendar-03" note="+31% vs daily avg" tone="up" />
        <KpiCard label="Avg Orders / Hour" value="118" icon="chart-analysis" note="▲ 4.0% vs previous period" tone="up" />
        <KpiCard label="Avg Peak Prep Time" value="11.4 min" icon="alert-circle" note="+2.1 min vs off-peak" tone="down" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[1.45fr_1fr]">
        <Card title="Crowd Heatmap (Day × Hour)" action={<span className="text-[12px] text-muted">Orders intensity</span>}>
          <div className="overflow-x-auto">
            <div className="grid min-w-[520px] grid-cols-[32px_repeat(14,minmax(0,1fr))] gap-1.5 text-[11px] text-muted">
              <span />
              {HOURS.map((hour) => (
                <span key={hour} className="text-center">
                  {hour}
                </span>
              ))}
              {DAYS.map((name, row) => (
                <div key={name} className="contents">
                  <span className="self-center">{name}</span>
                  {heat[row].map((value, col) => (
                    <span
                      key={col}
                      title={`${name} ${HOURS[col]}:00 · ${value}% of peak`}
                      className="h-[22px] rounded-[4px] transition-opacity"
                      style={{ backgroundColor: shade(value), opacity: dayVisible(name) ? 1 : 0.2 }}
                    />
                  ))}
                </div>
              ))}
            </div>
          </div>
          <div className="mt-3 flex items-center justify-end gap-1.5 text-[11px] text-muted">
            Low
            {SHADES.map((color) => (
              <span key={color} className="size-3 rounded-[3px]" style={{ backgroundColor: color }} />
            ))}
            Peak
          </div>
        </Card>

        <Card title="Orders by Hour" action={<Legend items={[["This Period", "#173046"], ["Previous Period", "#4280A7"]]} />}>
          <Bars data={byHour} colors={["#173046", "#4280A7"]} height={230} />
        </Card>
      </section>

      <Card title="Peak Hour Branch Comparison">
        <Table head={["Branch", "Peak Hour", "Peak Orders", "Prep Time", "Staff on Shift", "Recommendation"]} minWidth={720}>
          {rows.map((row) => (
            <tr key={row.branch} className={tr}>
              <td className={`${td} whitespace-nowrap font-medium`}>{branchFull(row.branch)}</td>
              <td className={td}>{row.peak}</td>
              <td className={td}>{row.orders}</td>
              <td className={td}>{row.prep.toFixed(1)} min</td>
              <td className={td}>{row.staff}</td>
              <td className={td}>
                <Pill tone={row.rec === "Optimal" ? "success" : "warning"}>{row.rec}</Pill>
              </td>
            </tr>
          ))}
        </Table>
      </Card>
      {toast}
    </div>
  );
}
