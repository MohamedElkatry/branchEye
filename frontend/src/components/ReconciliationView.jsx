import { useState } from "react";
import { useBranches } from "../branches";
import { Button, Card, Drawer, Field, Filter, KpiCard, Modal, Pill, Progress, Table, UploadBox, branchFull, downloadCsv, inputClass, td as tdBase, tr, useToast } from "./kit";

const td = `${tdBase} whitespace-nowrap`;
// Daily Reconciliation cells: 4px padding, as in Figma.
const cell = `${td} !px-1`;

// Mock daily POS (Foodics) vs ERP (Odoo) totals until both feeds are connected.
const initialDays = [
  { date: "Dec 04", branch: "Dammam 01", pos: 24800, erp: 18400, cause: "POS Sync Delay", status: "Discrepancy" },
  { date: "Dec 04", branch: "Riyadh 01", pos: 44200, erp: 44200, cause: "—", status: "Matched" },
  { date: "Dec 03", branch: "Jeddah 01", pos: 38910, erp: 35720, cause: "Aggregators Fee", status: "Under Review" },
  { date: "Dec 02", branch: "Riyadh 02", pos: 31150, erp: 29800, cause: "Void / Refund", status: "Discrepancy" },
  { date: "Dec 01", branch: "Riyadh 01", pos: 42600, erp: 42600, cause: "—", status: "Matched" },
];

const invoices = [
  { id: "INV-88241", time: "01:14 PM", payment: "Mada Card", amount: 3420, issue: "Unposted", tone: "danger" },
  { id: "INV-88255", time: "02:40 PM", payment: "Apple Pay", amount: 1980, issue: "Unposted", tone: "danger" },
  { id: "INV-88269", time: "04:05 PM", payment: "Cash", amount: 840, issue: "Missing Return", tone: "warning" },
];

const causes = [
  { label: "POS Sync Delay", value: 6400, color: "#B00020" },
  { label: "Aggregator Commission", value: 4280, color: "#BF7200" },
  { label: "Unposted Voids / Refunds", value: 3058, color: "#4280A7" },
];

const reasons = ["POS Offline Sync Batch Pending", "Aggregator Commission Not Booked", "Void / Refund Not Posted", "Manual Journal Error", "Other"];
const statusTone = { Discrepancy: "danger", Matched: "success", "Under Review": "warning", Reconciled: "info" };
const statusOptions = ["All Statuses", "Discrepancy", "Under Review", "Matched", "Reconciled"];
const sar = (value) => `SAR ${Math.round(value).toLocaleString("en-US")}`;
const keyOf = (row) => `${row.date}-${row.branch}`;

function ReconcileModal({ day, onClose, onConfirm }) {
  const [reason, setReason] = useState(reasons[0]);
  const [notes, setNotes] = useState("Manual Foodics Z-report verified. Odoo journal queued.");
  const gap = day.erp - day.pos;
  // Figma stat tiles: 67px tall, #ECF2F6 for all three, 12px label and 14px value.
  const tile = "flex flex-col gap-1 rounded-[16px] bg-[#ECF2F6] p-3";
  return (
    <Modal
      title="Reconcile Discrepancy"
      subtitle={`${day.date}, 2026 · ${branchFull(day.branch)}`}
      onClose={onClose}
      width={520}
      footer={
        <>
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" icon="check" onClick={() => onConfirm(reason)}>
            Confirm Reconciliation
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <div className="grid grid-cols-3 gap-3">
          <div className={tile}>
            <span className="text-[12px] leading-[1.5] text-muted">POS Sales</span>
            <span className="text-sm font-semibold leading-[1.5] text-ink">{sar(day.pos)}</span>
          </div>
          <div className={tile}>
            <span className="text-[12px] leading-[1.5] text-muted">ERP Sales</span>
            <span className="text-sm font-semibold leading-[1.5] text-ink">{sar(day.erp)}</span>
          </div>
          <div className={tile}>
            <span className="text-[12px] leading-[1.5] text-muted">Gap</span>
            <span className="text-sm font-semibold leading-[1.5] text-danger">{gap < 0 ? `−${sar(-gap)}` : sar(gap)}</span>
          </div>
        </div>
        <Field label="Resolution Reason">
          <select value={reason} onChange={(event) => setReason(event.target.value)} className={inputClass}>
            {reasons.map((item) => (
              <option key={item}>{item}</option>
            ))}
          </select>
        </Field>
        <Field label="Notes">
          <textarea value={notes} onChange={(event) => setNotes(event.target.value)} rows={3} className={`${inputClass} !h-[60px] py-2.5 !text-[12px]`} />
        </Field>
        <UploadBox label="Attach Proof (Z-Report / Bank Slip)" hint={null} className="!py-[12px]" accept="application/pdf,image/png,image/jpeg" />
      </div>
    </Modal>
  );
}

function InvoicesDrawer({ day, onClose, onReconcile }) {
  const variance = invoices.reduce((sum, row) => sum + row.amount, 0);
  return (
    <Drawer
      title={`Discrepancy Details — ${day.branch}`}
      onClose={onClose}
      width={560}
      header={
        <div className="flex flex-col gap-1.5">
          <h2 className="text-base font-semibold leading-[1.5] text-ink">
            Discrepancy Details — {day.branch} ({day.date})
          </h2>
          <span>
            <Pill tone="danger">Variance: {sar(variance)}</Pill>
          </span>
        </div>
      }
      footer={
        day.status !== "Matched" && day.status !== "Reconciled" ? (
          <Button variant="primary" icon="check" className="w-full" onClick={onReconcile}>
            Reconcile Discrepancy
          </Button>
        ) : null
      }
    >
      <div className="flex flex-col gap-5">
        <div className="flex justify-between rounded-xl bg-secondary-soft/50 p-4">
          <div>
            <p className="text-[11px] text-muted">POS Total</p>
            <p className="text-sm font-semibold text-ink">{sar(day.pos)}</p>
          </div>
          <div className="text-right">
            <p className="text-[11px] text-muted">ERP Posted</p>
            <p className="text-sm font-semibold text-ink">{sar(day.erp)}</p>
          </div>
        </div>
        {day.status === "Matched" ? (
          <p className="rounded-xl bg-success-soft px-3 py-3 text-[12px] font-medium text-success">All invoices for this day are posted in the ERP.</p>
        ) : (
          <Table head={["Invoice #", "Time", "Payment", "Amount", "Issue"]} minWidth={440}>
            {invoices.map((row) => (
              <tr key={row.id} className={tr}>
                <td className={`${td} font-medium`}>{row.id}</td>
                <td className={td}>{row.time}</td>
                <td className={td}>{row.payment}</td>
                <td className={td}>{sar(row.amount)}</td>
                <td className={td}>
                  <Pill tone={row.tone}>{row.issue}</Pill>
                </td>
              </tr>
            ))}
          </Table>
        )}
      </div>
    </Drawer>
  );
}

export default function ReconciliationView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const { names, records } = useBranches();
  const branchOptions = ["All branches", ...names];
  // One row per branch and day: with few branches, two mock rows can land on the same one.
  const [days, setDays] = useState(() => [...new Map(records(initialDays).map((row) => [keyOf(row), row])).values()]);
  const [status, setStatus] = useState("All Statuses");
  const [details, setDetails] = useState(null);
  const [reconciling, setReconciling] = useState(null);
  const [running, setRunning] = useState(false);
  const [toast, showToast] = useToast();

  const rows = days.filter((row) => (status === "All Statuses" || row.status === status) && (branch === "All branches" || row.branch === branch));
  const find = (key) => days.find((row) => keyOf(row) === key);
  const maxCause = Math.max(...causes.map((row) => row.value));

  function runReconciliation() {
    setRunning(true);
    setTimeout(() => {
      setRunning(false);
      showToast("Reconciliation finished · 2 discrepancies still open");
    }, 900);
  }

  function exportCsv() {
    downloadCsv("pos-vs-erp.csv", [["Date", "Branch", "POS (SAR)", "ERP (SAR)", "Variance", "Probable Cause", "Status"], ...rows.map((row) => [row.date, branchFull(row.branch), row.pos, row.erp, row.erp - row.pos, row.cause, row.status])]);
    showToast("Reconciliation report exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="status" value={status} options={statusOptions} onChange={setStatus} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <div className="ml-auto flex gap-3">
          <Button icon="download" onClick={exportCsv}>
            Export
          </Button>
          <Button variant="primary" icon="sync" onClick={runReconciliation} disabled={running}>
            {running ? "Running…" : "Run Reconciliation"}
          </Button>
        </div>
      </div>

      <section className="grid grid-cols-1 gap-6 bg-white sm:grid-cols-2 xl:grid-cols-5">
        <KpiCard small label="POS Sales" prefix="SAR" value="3,954,948" icon="file-dollar" note="Foodics POS" />
        <KpiCard small label="ERP Sales" prefix="SAR" value="3,941,210" icon="file-dollar" note="Odoo Ledger" />
        <KpiCard small label="Variance" prefix="SAR" value="13,738" icon="chart-analysis" note="0.35% gap" tone="warn" />
        <KpiCard small label="Match Rate" value="92%" icon="checkmark-circle-01" note="▲ 1.8% vs last mo" tone="up" />
        <KpiCard small label="Open Discrepancies" value={String(days.filter((row) => row.status === "Discrepancy" || row.status === "Under Review").length + 3)} icon="alert-circle" note="Oldest: 5 days" tone="down" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[767fr_383fr]">
        <Card title="Daily Reconciliation">
          <Table head={["Date", "Branch", "POS", "ERP", "Variance", "Probable Cause", "Status", "Action"]} minWidth={570} compact widths={["9.5%", "14.2%", "11.4%", "11.4%", "10.3%", "16.4%", "14.6%", "12.2%"]}>
            {rows.map((row) => {
              const gap = row.erp - row.pos;
              const key = keyOf(row);
              return (
                <tr key={key} className={`${tr} cursor-pointer hover:bg-[#FAFAFA]`} onClick={() => setDetails(key)}>
                  <td className={cell}>{row.date}</td>
                  <td className={`${cell} font-medium`}>{row.branch}</td>
                  <td className={cell}>{row.pos.toLocaleString("en-US")}</td>
                  <td className={cell}>{row.erp.toLocaleString("en-US")}</td>
                  <td className={`${cell} ${row.status === "Discrepancy" ? "text-danger" : ""}`}>{gap < 0 ? `−${Math.abs(gap).toLocaleString("en-US")}` : gap.toLocaleString("en-US")}</td>
                  <td className={cell}>{row.cause}</td>
                  <td className={cell}>
                    <Pill tone={statusTone[row.status]}>{row.status}</Pill>
                  </td>
                  <td className={cell} onClick={(event) => event.stopPropagation()}>
                    {row.status === "Discrepancy" ? (
                      <button type="button" onClick={() => setReconciling(key)} className="text-[12px] font-medium text-danger hover:underline">
                        Reconcile
                      </button>
                    ) : row.status === "Under Review" ? (
                      <button type="button" onClick={() => showToast(`Note added to ${row.branch} · ${row.date}`)} className="text-[12px] font-medium text-secondary hover:underline">
                        Add Note
                      </button>
                    ) : (
                      <button type="button" onClick={() => setDetails(key)} className="text-[12px] font-medium text-secondary hover:underline">
                        View
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
            {!rows.length && (
              <tr>
                <td colSpan={8} className={`${cell} py-8 text-center text-muted`}>
                  No days match your filters.
                </td>
              </tr>
            )}
          </Table>
        </Card>
        {/* Figma groups this column in one white block with square corners. */}
        <div className="flex flex-col gap-6 bg-white">
          <Card flat title="Variance by Cause">
            <ul className="flex flex-col gap-3.5">
              {causes.map((row) => (
                <li key={row.label} className="flex flex-col gap-1.5">
                  <div className="flex justify-between text-[12px] leading-[1.5]">
                    <span className="text-ink">{row.label}</span>
                    <span className="text-muted">{sar(row.value)}</span>
                  </div>
                  <Progress value={(row.value / maxCause) * 100} color={row.color} className="w-full" />
                </li>
              ))}
            </ul>
          </Card>
          <Card flat title="Integration Status">
            <dl className="flex flex-col gap-2.5 text-[12px] leading-[1.5]">
              <div className="flex justify-between gap-3">
                <dt className="text-muted">POS · Foodics</dt>
                <dd className="font-medium text-warning">Synced (1 branch delayed)</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted">ERP · Odoo</dt>
                <dd className="font-medium text-success">Connected · Healthy</dd>
              </div>
              <div className="flex justify-between gap-3">
                <dt className="text-muted">Allowed Tolerance</dt>
                <dd className="font-medium text-ink">0.1% or SAR 50</dd>
              </div>
            </dl>
          </Card>
        </div>
      </section>

      {details && (
        <InvoicesDrawer
          day={find(details)}
          onClose={() => setDetails(null)}
          onReconcile={() => {
            setReconciling(details);
            setDetails(null);
          }}
        />
      )}
      {reconciling && (
        <ReconcileModal
          day={find(reconciling)}
          onClose={() => setReconciling(null)}
          onConfirm={(reason) => {
            const day = find(reconciling);
            setDays((current) => current.map((row) => (keyOf(row) === reconciling ? { ...row, status: "Reconciled", cause: reason } : row)));
            setReconciling(null);
            showToast(`${day.branch} · ${day.date} reconciled`);
          }}
        />
      )}
      {toast}
    </div>
  );
}
