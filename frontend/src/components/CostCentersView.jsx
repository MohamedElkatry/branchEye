import { useState } from "react";
import { useBranches } from "../branches";
import { targetNote, useTargets } from "../targets";
import { Bars, Button, Card, Drawer, Filter, KpiCard, LineChart, Pill, Table, downloadCsv, td as tdBase, tr, useToast } from "./kit";

const td = `${tdBase} whitespace-nowrap`;

// Mock ERP cost-center totals (SAR) until the Odoo ledger is connected.
const centers = [
  { name: "Raw Materials", actual: 1165000, budget: 1210000, share: 29.5 },
  { name: "Salaries", actual: 782400, budget: 780000, share: 19.8 },
  { name: "Rent", actual: 420000, budget: 420000, share: 10.6 },
  { name: "Utilities", actual: 198200, budget: 185000, share: 5.0 },
  { name: "Marketing", actual: 164000, budget: 190000, share: 4.1 },
  { name: "Maintenance", actual: 112000, budget: 131600, share: 2.8 },
];

const entries = {
  "Raw Materials": [
    { id: "JE-9041", date: "02/12", branch: "Riyadh 01", text: "Wagyu beef batch #44", amount: 48200 },
    { id: "JE-9038", date: "01/12", branch: "Jeddah 01", text: "Dairy & cheese restock", amount: 31500 },
    { id: "JE-9032", date: "30/11", branch: "Riyadh 02", text: "Brioche bun weekly PO", amount: 19800 },
  ],
  Salaries: [
    { id: "JE-9020", date: "28/11", branch: "All", text: "November payroll", amount: 782400 },
  ],
  Utilities: [
    { id: "JE-9044", date: "03/12", branch: "Dammam 01", text: "Electricity — chiller repair period", amount: 21400 },
    { id: "JE-9031", date: "30/11", branch: "Riyadh 01", text: "Water & gas", amount: 9800 },
  ],
};

const byBranch = [
  { label: "Riyadh 01", values: [820, 800] },
  { label: "Jeddah 01", values: [760, 740] },
  { label: "Riyadh 02", values: [690, 720] },
  { label: "Dammam 01", values: [570, 580] },
];

const monthly = [2.62, 2.7, 2.68, 2.75, 2.72, 2.84];
const sar = (value) => `SAR ${Math.round(value).toLocaleString("en-US")}`;
const signed = (value) => (value > 0 ? `+${value.toLocaleString("en-US")}` : value < 0 ? `−${Math.abs(value).toLocaleString("en-US")}` : "0");
const centerOptions = ["All Cost Centers", ...centers.map((item) => item.name)];

function EntriesDrawer({ center, onClose }) {
  const { records } = useBranches();
  const gap = center.actual - center.budget;
  const list = records(entries[center.name] ?? [{ id: "JE-9010", date: "01/12", branch: "All", text: `${center.name} monthly accrual`, amount: center.actual }]);
  return (
    <Drawer
      title={`${center.name} — ERP Journal Entries`}
      onClose={onClose}
      width={560}
      header={
        <div className="flex flex-col gap-1.5">
          <h2 className="text-base font-semibold leading-[1.5] text-ink">{center.name} — ERP Journal Entries</h2>
          <span>
            <Pill tone={gap > 0 ? "danger" : "success"}>{gap > 0 ? `Over Budget (+SAR ${gap.toLocaleString("en-US")})` : `Within Budget (SAR ${Math.abs(gap).toLocaleString("en-US")} left)`}</Pill>
          </span>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <div className="flex justify-between rounded-xl bg-secondary-soft/50 p-4">
          <div>
            <p className="text-[11px] text-muted">Actual</p>
            <p className="text-sm font-semibold text-ink">{sar(center.actual)}</p>
          </div>
          <div className="text-right">
            <p className="text-[11px] text-muted">Budget</p>
            <p className="text-sm font-semibold text-ink">{sar(center.budget)}</p>
          </div>
        </div>
        <Table head={["Entry #", "Date", "Branch", "Description", "Amount"]} minWidth={460}>
          {list.map((row) => (
            <tr key={row.id} className={tr}>
              <td className={`${td} font-medium`}>{row.id}</td>
              <td className={td}>{row.date}</td>
              <td className={td}>{row.branch}</td>
              <td className={td}>{row.text}</td>
              <td className={`${td} font-medium`}>{sar(row.amount)}</td>
            </tr>
          ))}
        </Table>
      </div>
    </Drawer>
  );
}

export default function CostCentersView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const { names, figures } = useBranches();
  const targets = useTargets();
  const branchOptions = ["All branches", ...names];
  const [center, setCenter] = useState("All Cost Centers");
  const [selected, setSelected] = useState(null);
  const [toast, showToast] = useToast();

  const rows = centers.filter((row) => center === "All Cost Centers" || row.name === center);

  function exportCsv() {
    downloadCsv("cost-centers.csv", [["Cost Center", "Actual (SAR)", "Budget (SAR)", "Variance", "% of Sales", "Status"], ...rows.map((row) => [row.name, row.actual, row.budget, row.actual - row.budget, row.share, row.actual > row.budget ? "Over Budget" : "Within Budget"])]);
    showToast("Cost centers exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="center" value={center} options={centerOptions} onChange={setCenter} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Button icon="download" onClick={exportCsv} className="ml-auto">
          Export
        </Button>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Total Expenses" prefix="SAR" value="2,841,600" icon="file-dollar" note="▼ 2.6% vs budget" tone="up" />
        <KpiCard label="vs Budget" value="97.4%" icon="checkmark-circle-01" note="SAR 75K under budget" tone="up" />
        <KpiCard label="Top Cost Center" value="Raw Materials" icon="layers-01" note="41% of expenses" />
        <KpiCard label="Expenses % of Sales" value="71.8%" icon="chart-analysis" {...targetNote(71.8, targets.expensesPercent)} />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[767fr_383fr]">
        <Card title="Expenses by Cost Center">
          <Table head={["Cost Center", "Actual (SAR)", "Budget (SAR)", "Variance", "% of Sales", "Status"]} minWidth={600}>
            {rows.map((row) => {
              const gap = row.actual - row.budget;
              return (
                <tr key={row.name} className={`${tr} cursor-pointer hover:bg-[#FAFAFA]`} onClick={() => setSelected(row.name)}>
                  <td className={`${td} font-medium`}>{row.name}</td>
                  <td className={td}>{row.actual.toLocaleString("en-US")}</td>
                  <td className={td}>{row.budget.toLocaleString("en-US")}</td>
                  <td className={`${td} font-medium ${gap > 0 ? "text-danger" : "text-success"}`}>{signed(gap)}</td>
                  <td className={td}>{row.share.toFixed(1)}%</td>
                  <td className={td}>
                    <Pill tone={gap > 0 ? "danger" : "success"}>{gap > 0 ? "Over Budget" : "Within Budget"}</Pill>
                  </td>
                </tr>
              );
            })}
          </Table>
        </Card>
        {/* Figma groups this column in one white block with square corners. */}
        <div className="flex flex-col gap-6 bg-white">
          <Card flat title="By Branch (Actual vs Budget)">
            <Bars data={figures(byBranch, "label")} names={["Actual", "Budget"]} colors={["#173046", "#4280A7"]} height={138} highlight={branch === "All branches" ? undefined : (item) => item.label === branch} />
          </Card>
          <Card flat title="Monthly Trend">
            <LineChart lines={[{ values: monthly, color: "#173046" }]} labels={["Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]} height={140} grid={[0.25, 0.64]} format={(value) => `SAR ${value.toFixed(1)}M`} />
          </Card>
        </div>
      </section>

      {selected && <EntriesDrawer center={centers.find((row) => row.name === selected)} onClose={() => setSelected(null)} />}
      {toast}
    </div>
  );
}
