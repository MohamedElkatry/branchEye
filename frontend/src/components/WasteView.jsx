import { useState } from "react";
import { directory } from "./BranchesView";
import { Button, Card, Field, Filter, KpiCard, LineChart, Modal, Pill, Progress, Ring, Table, UploadBox, downloadCsv, inputClass, td, tr, useToast } from "./kit";

// Mock waste data until the stock-movement feed is connected.
const reasons = [
  { label: "Overproduction", value: 41, color: "#173046" },
  { label: "Expiration", value: 27, color: "#4280A7" },
  { label: "Spoilage", value: 18, color: "#BF7200" },
  { label: "Customer Return", value: 9, color: "#B00020" },
  { label: "Other", value: 5, color: "#C9CED6" },
];

const byBranch = [
  { name: "Riyadh 01", value: 16420 },
  { name: "Jeddah 01", value: 13180 },
  { name: "Riyadh 02", value: 11050 },
  { name: "Dammam 01", value: 8270 },
];

const trend = [1.42, 1.36, 1.38, 1.3, 1.33, 1.26, 1.29, 1.24];
const trendLabels = ["W1", "W2", "W3", "W4", "W5", "W6", "W7", "W8"];

const initialLog = [
  { when: "Today, 11:20 PM", branch: "Riyadh 01", item: "Brioche Burger Bun", qty: "48 pcs", value: 192, reason: "Overproduction", by: "Khalid M. (Shift Lead)" },
  { when: "Today, 04:10 PM", branch: "Jeddah 01", item: "Fresh Romaine Lettuce", qty: "6.5 kg", value: 130, reason: "Expiration", by: "Sara A. (Prep Chef)" },
  { when: "Yesterday, 09:45 PM", branch: "Riyadh 02", item: "Wagyu Beef Patty", qty: "3.2 kg", value: 384, reason: "Spoilage", by: "Tariq M. (Manager)" },
];

// Rough unit costs for the modal's value estimate.
const unitCost = { "Brioche Burger Bun": 4, "Fresh Romaine Lettuce": 20, "Wagyu Beef Patty": 120, "Cheddar Cheese": 45, "Heavy Cream 35%": 18 };

const label = (name) => {
  const item = directory.find((row) => row.name === name);
  return item ? `${item.name} - ${item.district}` : name;
};
const branchOptions = ["All branches", ...directory.map((item) => item.name)];
const reasonOptions = ["All Reasons", ...reasons.map((item) => item.label)];

function LogWasteModal({ onClose, onSave }) {
  const [form, setForm] = useState({ branch: "Riyadh 01", item: "Brioche Burger Bun", qty: "48", unit: "pcs", reason: "Overproduction" });
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));
  const valid = form.item.trim() && Number(form.qty) > 0;

  return (
    <Modal
      title="Log Waste Entry"
      onClose={onClose}
      width={520} gap={18}
      footer={
        <>
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" icon="plus" disabled={!valid} onClick={() => onSave(form)}>
            Save Waste
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-[18px]">
        <Field label="Branch">
          <select value={form.branch} onChange={set("branch")} className={inputClass}>
            {directory.map((item) => (
              <option key={item.name} value={item.name}>
                {label(item.name)}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Item">
          <input list="waste-items" value={form.item} onChange={set("item")} placeholder="Search item..." className={inputClass} />
          <datalist id="waste-items">
            {Object.keys(unitCost).map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
        </Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Quantity">
            <input type="number" min="0" step="0.1" value={form.qty} onChange={set("qty")} className={inputClass} />
          </Field>
          <Field label="Unit">
            <select value={form.unit} onChange={set("unit")} className={inputClass}>
              {["pcs", "kg", "L"].map((unit) => (
                <option key={unit}>{unit}</option>
              ))}
            </select>
          </Field>
        </div>
        <Field label="Reason">
          <select value={form.reason} onChange={set("reason")} className={inputClass}>
            {reasons.map((item) => (
              <option key={item.label}>{item.label}</option>
            ))}
          </select>
        </Field>
        <UploadBox label="Upload waste photo (optional)" className="!gap-1.5 !py-[24px]" />
      </div>
    </Modal>
  );
}

export default function WasteView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const [reason, setReason] = useState("All Reasons");
  const [log, setLog] = useState(initialLog);
  const [logging, setLogging] = useState(false);
  const [toast, showToast] = useToast();

  const rows = log.filter((row) => (branch === "All branches" || row.branch === branch) && (reason === "All Reasons" || row.reason === reason));
  const maxBranch = Math.max(...byBranch.map((item) => item.value));

  function exportCsv() {
    downloadCsv("waste-log.csv", [["Date & Time", "Branch", "Item", "Quantity", "Value (SAR)", "Reason", "Logged By"], ...rows.map((row) => [row.when, label(row.branch), row.item, row.qty, row.value, row.reason, row.by])]);
    showToast("Waste log exported successfully");
  }

  function save(form) {
    const value = Math.round(Number(form.qty) * (unitCost[form.item] ?? 10));
    setLog((current) => [{ when: "Just now", branch: form.branch, item: form.item, qty: `${form.qty} ${form.unit}`, value, reason: form.reason, by: "You" }, ...current]);
    setLogging(false);
    showToast("Waste entry saved");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="reason" value={reason} options={reasonOptions} onChange={setReason} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <div className="ml-auto flex gap-3">
          <Button variant="primary" icon="plus" onClick={() => setLogging(true)}>
            Log Waste
          </Button>
          <Button icon="download" onClick={exportCsv}>
            Export
          </Button>
        </div>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Waste Value" prefix="SAR" value="48,920" icon="file-dollar" note="▼ 8.4% vs previous period" tone="up" />
        <KpiCard label="Waste % of Sales" value="1.24%" icon="chart-analysis" note="Target: 1.0% · above target" tone="warn" />
        <KpiCard label="Top Reason" value="Overproduction" icon="alert-circle" note="41% of total waste" />
        <KpiCard label="Top Wasted Item" value="Burger Bun" icon="layers-01" note="SAR 6,240 this month" tone="down" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <Card title="Waste Trend" action={<span className="text-[12px] text-muted">vs Target (1.0%)</span>}>
          <LineChart
            lines={[
              { values: trend, color: "#173046" },
              { values: trend.map(() => 1), color: "#B00020", dashed: true },
            ]}
            labels={trendLabels}
            height={190}
            grid={[]}
            format={(value) => `${value.toFixed(1)}%`}
          />
        </Card>
        <Card title="By Reason">
          <div className="flex flex-wrap items-center gap-5">
            <Ring rows={reasons} size={150} />
            <ul className="flex min-w-[150px] flex-1 flex-col gap-2 text-[12px] leading-[1.5]">
              {reasons.map((row) => (
                <li key={row.label} className="flex items-center justify-between gap-3">
                  <span className="inline-flex items-center gap-2 text-ink">
                    <span className="size-2 rounded-full" style={{ backgroundColor: row.color }} />
                    {row.label}
                  </span>
                  <span className="text-muted">{row.value}%</span>
                </li>
              ))}
            </ul>
          </div>
        </Card>
        <Card title="By Branch">
          <ul className="flex flex-col gap-4">
            {byBranch.map((row) => (
              <li key={row.name} className="flex flex-col gap-1.5">
                <div className="flex justify-between text-[12px] leading-[1.5]">
                  <span className="text-ink">{label(row.name)}</span>
                  <span className="text-muted">SAR {row.value.toLocaleString("en-US")}</span>
                </div>
                <Progress value={(row.value / maxBranch) * 100} color="#173046" className="w-full" />
              </li>
            ))}
          </ul>
        </Card>
      </section>

      <Card title="Waste Log">
        <Table head={["Date & Time", "Branch", "Item", "Quantity", "Value", "Reason", "Logged By"]} minWidth={820}>
          {rows.map((row, index) => (
            <tr key={`${row.when}-${row.item}-${index}`} className={tr}>
              <td className={td}>{row.when}</td>
              <td className={td}>{label(row.branch)}</td>
              <td className={`${td} font-medium`}>{row.item}</td>
              <td className={td}>{row.qty}</td>
              <td className={`${td} font-medium text-danger`}>SAR {row.value.toLocaleString("en-US")}</td>
              <td className={td}>
                <Pill tone="neutral">{row.reason}</Pill>
              </td>
              <td className={td}>{row.by}</td>
            </tr>
          ))}
          {!rows.length && (
            <tr>
              <td colSpan={7} className={`${td} py-8 text-center text-muted`}>
                No waste entries match your filters.
              </td>
            </tr>
          )}
        </Table>
      </Card>

      {logging && <LogWasteModal onClose={() => setLogging(false)} onSave={save} />}
      {toast}
    </div>
  );
}
