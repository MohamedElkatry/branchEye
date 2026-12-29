import { useEffect, useState } from "react";
import { getList, messageOf } from "../auth/api";
import { BranchSelect, useBranches } from "../branches";
import { formatTarget, targetNote, useTargets } from "../targets";
import { Button, Card, Field, Filter, KpiCard, LineChart, Modal, Pill, Progress, Ring, Table, UploadBox, branchFull, downloadCsv, inputClass, td, tr, useToast } from "./kit";

// Mock waste data until the stock-movement feed is connected.
const reasons = [
  { label: "Overproduction", value: 41, color: "#173046" },
  { label: "Expiration", value: 27, color: "#4280A7" },
  { label: "Spoilage", value: 18, color: "#BF7200" },
  { label: "Customer Return", value: 9, color: "#B00020" },
  { label: "Other", value: 5, color: "#C9CED6" },
];

const mockByBranch = [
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

const mockReasons = reasons.map((item) => item.label);

// The company's reasons for new entries (Settings, Lists): the mock ones until they load, or if it has none.
function useReasons() {
  const [names, setNames] = useState(mockReasons);
  useEffect(() => {
    if (__DEMO_WITHOUT_API__) return;
    getList("waste-reasons").then((list) => {
      const active = list.filter((item) => item.isActive).map((item) => item.name);
      if (active.length) setNames(active);
    }, messageOf);
  }, []);
  return names;
}

function LogWasteModal({ reasonNames, onClose, onSave }) {
  const { activeNames } = useBranches();
  const [form, setForm] = useState({ branch: activeNames[0] ?? "", item: "Brioche Burger Bun", qty: "48", unit: "pcs", reason: reasonNames[0] });
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));
  const valid = form.branch && form.item.trim() && Number(form.qty) > 0;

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
          <BranchSelect value={form.branch} onChange={(branch) => setForm((current) => ({ ...current, branch }))} />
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
            {reasonNames.map((name) => (
              <option key={name}>{name}</option>
            ))}
          </select>
        </Field>
        <UploadBox label="Upload waste photo (optional)" className="!gap-1.5 !py-[24px]" />
      </div>
    </Modal>
  );
}

export default function WasteView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const { names, figures, records } = useBranches();
  const branchOptions = ["All branches", ...names];
  const byBranch = figures(mockByBranch);
  const reasonNames = useReasons();
  const { wastePercent: target } = useTargets();
  const [reason, setReason] = useState("All Reasons");
  const [log, setLog] = useState(() => records(initialLog));
  const [logging, setLogging] = useState(false);
  const [toast, showToast] = useToast();

  const rows = log.filter((row) => (branch === "All branches" || row.branch === branch) && (reason === "All Reasons" || row.reason === reason));
  const maxBranch = Math.max(...byBranch.map((item) => item.value));

  function exportCsv() {
    downloadCsv("waste-log.csv", [["Date & Time", "Branch", "Item", "Quantity", "Value (SAR)", "Reason", "Logged By"], ...rows.map((row) => [row.when, branchFull(row.branch), row.item, row.qty, row.value, row.reason, row.by])]);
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
        <Filter id="reason" value={reason} options={["All Reasons", ...new Set([...mockReasons, ...reasonNames])]} onChange={setReason} openMenu={openMenu} setOpenMenu={setOpenMenu} />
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
        <KpiCard label="Waste Value" prefix="SAR" value={byBranch.reduce((sum, row) => sum + row.value, 0).toLocaleString("en-US")} icon="file-dollar" note="▼ 8.4% vs previous period" tone="up" />
        <KpiCard label="Waste % of Sales" value="1.24%" icon="chart-analysis" {...targetNote(1.24, target)} />
        <KpiCard label="Top Reason" value="Overproduction" icon="alert-circle" note="41% of total waste" />
        <KpiCard label="Top Wasted Item" value="Burger Bun" icon="layers-01" note="SAR 6,240 this month" tone="down" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <Card title="Waste Trend" action={target && <span className="text-[12px] text-muted">vs Target ({formatTarget(target)})</span>}>
          <LineChart
            lines={[
              { values: trend, color: "#173046" },
              ...(target ? [{ values: trend.map(() => target), color: "#B00020", dashed: true }] : []),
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
                  <span className="text-ink">{branchFull(row.name)}</span>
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
              <td className={td}>{branchFull(row.branch)}</td>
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

      {logging && <LogWasteModal reasonNames={reasonNames} onClose={() => setLogging(false)} onSave={save} />}
      {toast}
    </div>
  );
}
