import { useEffect, useMemo, useRef, useState } from "react";
import { Button, Drawer, Field, Filter, Icon, Modal, Pill, SearchBox, Tabs, branchFull, downloadCsv, inputClass, useToast } from "./kit";

// Mock alerts until the backend sends real ones. "Ahmed Ali" plays the
// signed-in user, so "Assigned to Me" has something to show.
const ME = "Ahmed Ali";
const MANAGER = "Tariq Saad";
const owners = ["Ahmed Ali", "Omar K.", "Sara M.", "Khalid R."];
const slaOptions = ["2 hours", "4 hours", "8 hours", "24 hours"];

const typeInsights = {
  "Inventory & Waste": {
    ai: "Evening chicken prep shows a recurring variance pattern. Over-preparation before the dinner shift may be contributing to reported waste.",
    factors: ["Duplicate waste entries across shift handovers", "Freezer #2 stock adjustments or temperature issues", "Prep quantities not aligned with evening demand"],
    plan: ["Reconcile POS waste entries against the inventory log", "Check freezer #2 temperature and stock adjustments", "Compare evening chicken prep with sales demand", "Verify duplicate logs and attach supporting evidence"],
  },
  "POS Sync": {
    ai: "The terminal stopped sending batches right after a router restart. A dropped internet connection is the most likely cause.",
    factors: ["Branch internet outage or router restart", "Foodics terminal logged out after an update", "Sync queue stuck on a failed transaction"],
    plan: ["Call the branch to confirm the terminal is online", "Trigger a manual sync from the Foodics console", "Compare the cash drawer total with today's synced sales", "Record the outage window in the branch log"],
  },
  "Food Cost": {
    ai: "Chicken breast prices rose from the main supplier while menu prices stayed the same, pushing the food cost ratio up.",
    factors: ["Supplier price increase on chicken breast", "Higher portion sizes on the grill line", "Promotions on high-cost items"],
    plan: ["Compare the last 3 invoices from Al-Watania", "Request quotes from alternative suppliers", "Audit grill portion sizes during peak hours", "Review promotion mix with the menu team"],
  },
  Reconciliation: {
    ai: "One Mada card settlement batch appears in POS but has not been posted to the ERP yet.",
    factors: ["Settlement batch posted late by the bank", "Manual journal entry missing in ERP", "Refund recorded in POS only"],
    plan: ["Download the Mada settlement report for the day", "Match each batch against ERP journal entries", "Post the missing entry or attach the bank note", "Re-run reconciliation for the day"],
  },
  Sales: {
    ai: "Weekday dine-in traffic dropped after a nearby competitor opened. Delivery orders held steady.",
    factors: ["New competitor opened within 1 km", "Lunch promotion ended last week", "Fewer staff on weekday shifts"],
    plan: ["Compare daily covers with the same weeks last year", "Review weekday staffing against forecast", "Test a lunch offer for two weeks", "Share findings with the area manager"],
  },
};

const seed = [
  {
    id: "ALT-101", severity: "Critical", type: "POS Sync", branch: "Dammam 01", assignee: "Omar K.", ago: "3 hours ago", status: "New",
    title: "No POS sales received from Foodics terminal for 3 consecutive hours",
    desc: "Last synced transaction was at 10:15 AM (SAR 17,160 today). Verify branch internet connection or trigger manual sync.",
    impact: "-9,800", detected: "0 transactions since 10:15 AM", threshold: "Sync gap ≤ 60 minutes", source: "Foodics POS Sync Log",
    period: "Nov 28, 2026 · 10:15 AM – 01:15 PM", captured: "Nov 28, 2026 · 01:15 PM", updated: "Nov 28, 2026 · 01:20 PM",
  },
  {
    id: "ALT-104", severity: "Critical", type: "Inventory & Waste", branch: "Riyadh 01", assignee: ME, ago: "5 hours ago", status: "In Progress",
    title: "Food Waste Exceeded Approved Threshold",
    desc: "Food waste reached 52.0% of Net Sales, exceeding the approved ≤ 25.0% threshold by 27.0 percentage points.",
    impact: "-21,000", detected: "52.0% (260,000 SAR)", threshold: "≤ 25.0% of Net Sales", source: "Foodics POS & Inventory Log",
    period: "Nov 01 – Nov 30, 2026", captured: "Nov 28, 2026 · 01:45 AM", updated: "Nov 28, 2026 · 03:10 AM",
    audit: [
      { label: "Generated", note: "Detected by BranchEye rules engine", time: "Nov 28 · 01:45 AM" },
      { label: `Assigned to ${ME}`, note: `by ${MANAGER} (SLA: 4h)`, time: "Nov 28 · 02:00 AM" },
      { label: "Acknowledged", note: `by ${ME}`, time: "Nov 28 · 02:20 AM" },
      { label: "In Progress", note: `by ${ME}`, time: "Nov 28 · 02:35 AM" },
      { label: "Progress update", note: `by ${ME}: reconciling waste entries for the evening shift`, time: "Nov 28 · 03:10 AM" },
    ],
  },
  {
    id: "ALT-102", severity: "Warning", type: "Food Cost", branch: "Jeddah 01", assignee: ME, ago: "Yesterday", status: "Assigned",
    title: "Food cost ratio climbed to 33.8% this week",
    desc: "Above the 31.0% target, driven by a 6.2% increase in chicken breast prices from Al-Watania.",
    impact: "-14,200", detected: "33.8% of Net Sales", threshold: "≤ 31.0% of Net Sales", source: "ERP Purchase Invoices",
    period: "Nov 21 – Nov 27, 2026", captured: "Nov 27, 2026 · 11:00 PM", updated: "Nov 28, 2026 · 08:00 AM",
  },
  {
    id: "ALT-103", severity: "Warning", type: "Reconciliation", branch: "Riyadh 02", assignee: null, ago: "Yesterday", status: "New",
    title: "POS vs ERP variance of SAR 6,400 on Nov 27",
    desc: "Card settlement batch missing from ERP. Match the Mada batch report before closing the day.",
    impact: "-6,400", detected: "SAR 6,400 unmatched", threshold: "Variance ≤ SAR 500 / day", source: "Foodics POS & ERP Ledger",
    period: "Nov 27, 2026", captured: "Nov 28, 2026 · 02:00 AM", updated: "Nov 28, 2026 · 02:00 AM",
  },
  {
    id: "ALT-105", severity: "Critical", type: "Sales", branch: "Riyadh 02", assignee: "Sara M.", ago: "2 days ago", status: "Needs Review",
    title: "Net sales 18% below forecast for 3 consecutive days",
    desc: "Weekday dine-in covers dropped while delivery stayed flat. Review staffing and local promotions.",
    impact: "-32,500", detected: "-18.2% vs forecast", threshold: "Within ±10% of forecast", source: "Foodics POS & Forecast Model",
    period: "Nov 24 – Nov 26, 2026", captured: "Nov 26, 2026 · 11:30 PM", updated: "Nov 27, 2026 · 04:00 PM",
    resolution: { by: "Sara M.", cause: "Competitor opening", summary: "Weekday covers fell after a nearby opening; lunch offer approved for a two-week test." },
  },
  {
    id: "ALT-098", severity: "Warning", type: "Inventory & Waste", branch: "Jeddah 01", assignee: ME, ago: "Nov 20", status: "Closed",
    title: "Chicken breast stock below minimum level",
    desc: "On-hand stock covered 0.8 days against a 2-day minimum. Emergency PR raised and received.",
    impact: "-2,100", detected: "0.8 days of cover", threshold: "≥ 2.0 days of cover", source: "Inventory Log",
    period: "Nov 20, 2026", captured: "Nov 20, 2026 · 07:00 AM", updated: "Nov 21, 2026 · 10:00 AM",
    closure: { by: MANAGER, note: "Emergency PR received and stock restored. Resolution reviewed; alert archived.", time: "Nov 21, 2026 · 10:00 AM" },
  },
  {
    id: "ALT-095", severity: "Critical", type: "POS Sync", branch: "Riyadh 01", assignee: "Omar K.", ago: "Nov 18", status: "Closed",
    title: "Foodics terminal offline during lunch peak",
    desc: "Terminal 2 stopped syncing between 12:10 PM and 01:40 PM. Sales were re-synced manually.",
    impact: "-4,300", detected: "90 minutes without sync", threshold: "Sync gap ≤ 60 minutes", source: "Foodics POS Sync Log",
    period: "Nov 18, 2026", captured: "Nov 18, 2026 · 01:40 PM", updated: "Nov 18, 2026 · 03:00 PM",
    closure: { by: MANAGER, note: "Router replaced and all transactions re-synced. Resolution reviewed; alert archived.", time: "Nov 18, 2026 · 03:45 PM" },
  },
].map((alert) => ({ ...alert, audit: alert.audit ?? [{ label: "Generated", note: "Detected by BranchEye rules engine", time: alert.captured.replace(", 2026", "") }] }));

const statusPill = {
  New: { tone: "dark", label: "New" },
  Assigned: { tone: "info", label: "Assigned" },
  "In Progress": { tone: "warning", label: "In Progress" },
  "Needs Review": { tone: "success", label: "Resolved · Needs Review" },
  Closed: { tone: "neutral", label: "Closed · Resolved" },
};

const nowStamp = () => new Date().toLocaleString("en-US", { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" }).replace(",", " ·");

function SeverityPill({ severity }) {
  return <Pill tone={severity === "Critical" ? "danger" : "warning"}>{severity}</Pill>;
}

function Select({ value, onChange, options }) {
  return (
    <select value={value} onChange={(event) => onChange(event.target.value)} className={`${inputClass} appearance-none bg-[url('/figma/chevron.svg')] bg-[length:20px] bg-[right_12px_center] bg-no-repeat pr-10`}>
      {options.map((option) => <option key={option}>{option}</option>)}
    </select>
  );
}

const textareaClass = "min-h-[84px] w-full resize-y rounded-xl border border-line bg-white px-3 py-2.5 text-sm text-ink outline-none focus:border-secondary";

export default function AlertsView({ readOnly = false }) {
  const [alerts, setAlerts] = useState(seed);
  const [tab, setTab] = useState("open");
  const [query, setQuery] = useState("");
  const [severity, setSeverity] = useState("All Severities");
  const [type, setType] = useState("All Types");
  const [branch, setBranch] = useState("All Branches");
  const [who, setWho] = useState("Anyone");
  const [openMenu, setOpenMenu] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [dialog, setDialog] = useState(null); // { kind, id }
  const [toast, notify] = useToast();
  const menusRef = useRef(null);

  useEffect(() => {
    if (!openMenu) return undefined;
    const close = (event) => !menusRef.current?.contains(event.target) && setOpenMenu(null);
    window.addEventListener("pointerdown", close);
    return () => window.removeEventListener("pointerdown", close);
  }, [openMenu]);

  const open = alerts.filter((alert) => alert.status !== "Closed");
  const source = tab === "open" ? open : alerts.filter((alert) => alert.status === "Closed");
  const counts = {
    critical: open.filter((alert) => alert.severity === "Critical").length,
    warnings: open.filter((alert) => alert.severity === "Warning").length,
    mine: open.filter((alert) => alert.assignee === ME).length,
  };

  const rows = useMemo(() => {
    const text = query.trim().toLowerCase();
    return source.filter((alert) =>
      (severity === "All Severities" || alert.severity === severity) &&
      (type === "All Types" || alert.type === type) &&
      (branch === "All Branches" || alert.branch === branch) &&
      (who === "Anyone" || alert.assignee === ME) &&
      (!text || `${alert.id} ${alert.title} ${alert.desc} ${alert.branch} ${alert.type}`.toLowerCase().includes(text)));
  }, [source, query, severity, type, branch, who]);

  const selected = alerts.find((alert) => alert.id === selectedId);
  const dialogAlert = dialog && alerts.find((alert) => alert.id === dialog.id);

  function update(id, changes, entry, message) {
    setAlerts((list) => list.map((alert) => (alert.id === id ? { ...alert, ...changes, audit: entry ? [...alert.audit, { ...entry, time: nowStamp() }] : alert.audit } : alert)));
    if (message) notify(message);
  }

  const act = {
    acknowledge: (id) => update(id, { status: "In Progress", assignee: alerts.find((a) => a.id === id).assignee ?? ME }, { label: "Acknowledged", note: `by ${ME}` }, `${id} acknowledged`),
    progress: (id) => update(id, { status: "In Progress" }, { label: "In Progress", note: `by ${ME}` }, `${id} marked In Progress`),
    open: (kind, id) => setDialog({ kind, id }),
  };

  function confirm(kind, values) {
    const id = dialog.id;
    if (kind === "assign") update(id, { assignee: values.owner, status: "Assigned", sla: values.sla }, { label: `Assigned to ${values.owner}`, note: `by ${MANAGER} (SLA: ${values.sla.replace(" hours", "h").replace(" hour", "h")})` }, `${id} assigned to ${values.owner}`);
    if (kind === "resolve") update(id, { status: "Needs Review", resolution: { by: ME, cause: values.cause, summary: values.summary } }, { label: "Resolution submitted", note: `by ${ME}: ${values.cause}` }, "Resolution sent to the Ops Manager for review");
    if (kind === "dismiss") update(id, { dismissRequested: true }, { label: "Dismissal requested", note: `by ${ME}: ${values.category}` }, "Dismissal request submitted for review");
    if (kind === "close") {
      update(id, { status: "Closed", closure: { by: MANAGER, note: values.note, time: nowStamp() } }, { label: "Closed & archived", note: `by ${MANAGER}` }, `${id} closed and archived`);
      setSelectedId(null);
    }
    if (kind === "reopen") update(id, { status: "In Progress", closure: null, resolution: null }, { label: "Reopened", note: `by ${MANAGER}: ${values.reason}` }, `${id} reopened`);
    setDialog(null);
  }

  const filterProps = { openMenu, setOpenMenu };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div role="tablist" className="flex h-11 items-start gap-6 border-b border-line">
          {[["open", `Open Alerts (${open.length})`], ["archive", "Archive"]].map(([id, label]) => (
            <button key={id} type="button" role="tab" aria-selected={tab === id} onClick={() => setTab(id)} className={`relative h-11 px-0.5 pt-[11px] pb-3 text-sm font-medium leading-[1.5] ${tab === id ? "text-primary" : "text-subtle"}`}>
              {label}
              {tab === id && <span className="absolute inset-x-0 -bottom-px h-0.5 rounded-sm bg-primary" />}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Pill tone="danger">{counts.critical} Critical</Pill>
          <Pill tone="warning">{counts.warnings} Warnings</Pill>
          <Pill tone="info">Assigned to Me: {counts.mine}</Pill>
        </div>
      </div>

      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <SearchBox value={query} onChange={setQuery} placeholder="Search alerts..." className="w-full sm:w-[260px]" />
        <Filter id="severity" value={severity} onChange={setSeverity} options={["All Severities", "Critical", "Warning"]} {...filterProps} />
        <Filter id="type" value={type} onChange={setType} options={["All Types", ...Object.keys(typeInsights)]} {...filterProps} />
        <Filter id="branch" value={branch} onChange={setBranch} options={["All Branches", "Jeddah 01", "Riyadh 01", "Riyadh 02", "Dammam 01"]} {...filterProps} />
        <Filter id="who" value={who} onChange={setWho} options={["Anyone", "Assigned to Me"]} {...filterProps} />
      </div>

      <div className="flex flex-col gap-3">
        {rows.map((alert) => <AlertCard key={alert.id} alert={alert} readOnly={readOnly} onOpen={() => setSelectedId(alert.id)} act={act} />)}
        {rows.length === 0 && (
          <div className="flex min-h-[360px] flex-col items-center justify-center gap-2 rounded-[20px] bg-white/80 p-10 text-center">
            <span className="mb-1 grid size-12 place-items-center rounded-full bg-success-soft text-success"><Icon name="check" className="size-6" /></span>
            <h2 className="text-base font-semibold leading-[1.5] text-ink">{source.length > 0 ? "No alerts match these filters" : tab === "open" ? "No open alerts" : "No archived alerts"}</h2>
            {source.length === 0 && tab === "open" && <p className="text-[12px] leading-[1.5] text-muted">Checked every hour · All branches operating within normal thresholds</p>}
          </div>
        )}
      </div>

      {selected && <AlertDrawer alert={selected} readOnly={readOnly} onClose={() => setSelectedId(null)} act={act} onExport={() => { exportAlert(selected); notify(`${selected.id} exported`); }} />}
      {dialogAlert && <ActionDialog kind={dialog.kind} alert={dialogAlert} onClose={() => setDialog(null)} onConfirm={(values) => confirm(dialog.kind, values)} />}
      {toast}
    </div>
  );
}

function exportAlert(alert) {
  downloadCsv(`${alert.id}.csv`, [
    ["Field", "Value"],
    ["Alert", `${alert.id} · ${alert.title}`],
    ["Severity", alert.severity], ["Status", statusPill[alert.status].label], ["Branch", branchFull(alert.branch)], ["Type", alert.type],
    ["Assignee", alert.assignee ?? "Unassigned"], ["Estimated Impact (SAR)", alert.impact],
    ["Detected Value", alert.detected], ["Approved Threshold", alert.threshold], ["Evaluation Period", alert.period],
    ["Data Source", alert.source], ["Last Updated", alert.updated],
    ...alert.audit.map((entry) => [`Audit · ${entry.time}`, `${entry.label} ${entry.note}`]),
  ]);
}

function AlertCard({ alert, readOnly, onOpen, act }) {
  const stop = (fn) => (event) => { event.stopPropagation(); fn(); };
  const canWork = !readOnly && (alert.status === "New" || alert.status === "Assigned");
  return (
    <article onClick={onOpen} className="flex cursor-pointer flex-col gap-3 rounded-[20px] bg-white/80 p-5 transition hover:bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityPill severity={alert.severity} />
          <Pill tone="neutral">{alert.type}</Pill>
          {alert.status !== "New" && <Pill tone={statusPill[alert.status].tone}>{statusPill[alert.status].label}</Pill>}
          <span className="text-[12px] leading-[1.5] text-muted">{branchFull(alert.branch)}</span>
        </div>
        <span className="text-[12px] leading-[1.5] text-muted">Assignee: <span className="font-medium text-ink">{alert.assignee ?? "Unassigned"}</span> · {alert.ago}</span>
      </div>
      <div>
        <h3 className="text-sm font-semibold leading-[1.5] text-ink">{alert.title}</h3>
        <p className="mt-0.5 text-[12px] leading-[1.5] text-muted">{alert.desc}</p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {canWork && (
          <>
            <Button variant="primary" className="!h-9 !px-3" onClick={stop(() => act.acknowledge(alert.id))}>Acknowledge</Button>
            <Button variant="ghost" className="!h-9 !px-3" onClick={stop(() => act.progress(alert.id))}>In Progress</Button>
          </>
        )}
        {!readOnly && (alert.status === "New" || alert.status === "Assigned" || alert.status === "In Progress") && (
          <>
            <Button variant={alert.status === "In Progress" ? "primary" : "ghost"} className="!h-9 !px-3" onClick={stop(() => act.open("resolve", alert.id))}>Resolve</Button>
            <button type="button" onClick={stop(() => act.open("dismiss", alert.id))} className="px-2 text-sm font-medium text-muted hover:text-ink">Dismiss</button>
          </>
        )}
        {(readOnly || alert.status === "Needs Review" || alert.status === "Closed") && (
          <Button variant="ghost" className="!h-9 !px-3" onClick={stop(onOpen)}>{alert.status === "Needs Review" && !readOnly ? "Review" : "View Details"}</Button>
        )}
      </div>
    </article>
  );
}

function AlertDrawer({ alert, readOnly, onClose, act, onExport }) {
  const [tab, setTab] = useState("Info & AI Insights");
  const [done, setDone] = useState([]);
  const insight = typeInsights[alert.type];
  const pill = statusPill[alert.status];

  const exportBtn = <Button key="export" variant="ghost" icon="download" onClick={onExport}>Export</Button>;
  const footers = {
    New: [<Button key="a" variant="primary" onClick={() => act.open("assign", alert.id)}>Assign</Button>, exportBtn],
    Assigned: [<Button key="a" variant="primary" onClick={() => act.acknowledge(alert.id)}>Acknowledge</Button>, <Button key="r" variant="ghost" onClick={() => act.open("assign", alert.id)}>Reassign</Button>, exportBtn],
    "In Progress": [
      <Button key="m" className="!border-0 !bg-success !text-white" onClick={() => act.open("resolve", alert.id)}>Mark Resolved</Button>,
      <Button key="d" className="!border-danger !bg-white !text-danger" onClick={() => act.open("dismiss", alert.id)}>Dismiss</Button>,
      <Button key="r" variant="ghost" onClick={() => act.open("assign", alert.id)}>Reassign</Button>,
      exportBtn,
    ],
    "Needs Review": [<Button key="c" variant="primary" onClick={() => act.open("close", alert.id)}>Close &amp; Archive</Button>, <Button key="o" className="!border-danger !bg-white !text-danger" onClick={() => act.open("reopen", alert.id)}>Reopen</Button>, exportBtn],
    Closed: [<Button key="o" variant="primary" onClick={() => act.open("reopen", alert.id)}>Reopen Alert</Button>, exportBtn],
  };

  const header = (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[12px] font-medium leading-[1.5] text-muted">#{alert.id}</span>
        <Pill tone={pill.tone}>{pill.label}</Pill>
        <SeverityPill severity={alert.severity} />
      </div>
      <h2 className="text-base font-semibold leading-[1.5] text-ink">{alert.title}</h2>
      <p className="text-[12px] leading-[1.5] text-muted">{alert.branch} · {alert.type}</p>
    </div>
  );

  return (
    <Drawer title={alert.title} header={header} onClose={onClose} width={560} footer={readOnly ? exportBtn : footers[alert.status]}>
      <div className="flex flex-col gap-5">
        {readOnly && (
          <div className="rounded-xl bg-[#F4F5F7] px-4 py-3 text-[12px] leading-[1.5] text-subtle">
            <p><span className="font-semibold text-ink">Handled by:</span> {alert.assignee ?? "Unassigned"}</p>
            <p>Assigned by: {MANAGER} · CEO read-only view</p>
          </div>
        )}
        {alert.status === "Closed" && alert.closure && (
          <div className="rounded-xl bg-success-soft px-4 py-3 text-[12px] leading-[1.5] text-ink">
            <p className="font-semibold text-success">Closed by {alert.closure.by}</p>
            <p className="mt-1">Closure Note: {alert.closure.note}</p>
          </div>
        )}
        {alert.dismissRequested && alert.status !== "Closed" && (
          <div className="rounded-xl bg-warning-soft px-4 py-3 text-[12px] font-medium leading-[1.5] text-warning">Dismissal request pending review</div>
        )}

        <Tabs options={["Info & AI Insights", "Action Plan", "Audit Log"]} value={tab} onChange={setTab} label="Alert details" />

        {tab === "Info & AI Insights" && (
          <>
            <section className="flex flex-col gap-3">
              <h3 className="text-sm font-semibold leading-[1.5] text-ink">What Changed &amp; Financial Impact</h3>
              <p className="text-[12px] leading-[1.5] text-subtle">{alert.desc}</p>
              <div className="rounded-xl bg-[#FDECEE] px-4 py-3">
                <p className="text-[12px] font-medium leading-[1.5] text-danger">Estimated Variance Impact</p>
                <p className="text-2xl font-semibold leading-[1.4] text-danger">{alert.impact} <span className="text-sm">SAR</span></p>
                <p className="text-[11px] leading-[1.5] text-danger/80">Estimate only · Not a confirmed loss. Validate source records before taking action.</p>
              </div>
            </section>

            <section className="rounded-xl border border-line">
              <h3 className="border-b border-line px-4 py-3 text-sm font-semibold leading-[1.5] text-ink">Evidence &amp; Data Details</h3>
              {[
                ["Detected Value", alert.detected, true],
                ["Approved Threshold", alert.threshold],
                ["Evaluation Period", alert.period],
                ["Data Captured At", alert.captured],
                ["Data Source", alert.source],
                ["Last Updated", alert.updated],
              ].map(([label, value, strong]) => (
                <div key={label} className="flex items-center justify-between gap-4 border-b border-line/70 px-4 py-2.5 last:border-0">
                  <span className="text-[12px] leading-[1.5] text-muted">{label}</span>
                  <span className={`text-right text-[12px] leading-[1.5] ${strong ? "font-semibold text-danger" : "font-medium text-ink"}`}>{value}</span>
                </div>
              ))}
            </section>

            <section className="rounded-xl bg-[#F3EFFB] px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <Icon name="sparkle" className="size-4 text-[#6B4FBB]" />
                <h3 className="text-sm font-semibold leading-[1.5] text-[#4B3592]">AI Root-Cause Analysis</h3>
                <span className="rounded-full bg-white px-2 py-0.5 text-[11px] font-medium text-[#6B4FBB]">Hypothesis to Verify</span>
              </div>
              <p className="mt-2 text-[12px] leading-[1.5] text-ink">{insight.ai}</p>
              <p className="mt-2 text-[12px] font-semibold leading-[1.5] text-ink">Possible contributing factors</p>
              <ul className="mt-1 list-disc pl-5 text-[12px] leading-[1.6] text-subtle">
                {insight.factors.map((factor) => <li key={factor}>{factor}</li>)}
              </ul>
            </section>
          </>
        )}

        {tab === "Action Plan" && (
          <section className="flex flex-col gap-2">
            <h3 className="text-sm font-semibold leading-[1.5] text-ink">Recommended Action Plan</h3>
            {insight.plan.map((step) => {
              const checked = done.includes(step);
              return (
                <label key={step} className="flex cursor-pointer items-start gap-3 rounded-xl bg-success-soft/60 px-4 py-3 text-[12px] leading-[1.5] text-ink">
                  <input type="checkbox" checked={checked} disabled={readOnly} onChange={() => setDone(checked ? done.filter((item) => item !== step) : [...done, step])} className="mt-0.5 size-4 accent-[#1E8E5A]" />
                  <span className={checked ? "text-muted line-through" : ""}>{step}</span>
                </label>
              );
            })}
            <p className="text-[11px] leading-[1.5] text-muted">{done.length} of {insight.plan.length} steps done</p>
          </section>
        )}

        {tab === "Audit Log" && (
          <section className="flex flex-col">
            <h3 className="mb-3 text-sm font-semibold leading-[1.5] text-ink">Audit &amp; Change Log</h3>
            <ol className="relative flex flex-col gap-4 border-l border-line pl-5">
              {alert.audit.map((entry, index) => {
                const current = index === alert.audit.length - 1;
                return (
                  <li key={`${entry.label}-${index}`} className="relative">
                    <span className={`absolute -left-[26px] top-1 size-3 rounded-full border-2 border-white ${current ? "bg-secondary ring-2 ring-secondary/30" : "bg-[#C9CED6]"}`} />
                    <p className="text-[12px] font-semibold leading-[1.5] text-ink">{entry.label}{current && <span className="ml-2 text-[11px] font-medium text-secondary">Current</span>}</p>
                    <p className="text-[12px] leading-[1.5] text-muted">{entry.note}</p>
                    <p className="text-[11px] leading-[1.5] text-muted">{entry.time}</p>
                  </li>
                );
              })}
            </ol>
          </section>
        )}
      </div>
    </Drawer>
  );
}

function ActionDialog({ kind, alert, onClose, onConfirm }) {
  const [owner, setOwner] = useState(alert.assignee ?? ME);
  const [sla, setSla] = useState("4 hours");
  // Figma's sample text fits the waste alert only; other alerts start empty.
  const sample = alert.type === "Inventory & Waste";
  const [text, setText] = useState(!sample ? "" : {
    assign: "Verify the waste log against POS records and check freezer #2.",
    resolve: "Duplicate waste entry reconciled against Foodics POS and inventory records. Corrected log attached for verification.",
    dismiss: "",
    close: "Reviewed the reconciliation and verified the corrected waste log. Approved for closure and archiving.",
    reopen: "",
  }[kind]);
  const [cause, setCause] = useState("Duplicate waste log");
  const [category, setCategory] = useState("Duplicate record");
  const [file, setFile] = useState(sample ? "waste-log-reconciliation.pdf" : "");
  const [tried, setTried] = useState(false);
  const required = kind === "dismiss" || kind === "reopen" || kind === "resolve";
  const missing = required && !text.trim();

  const config = {
    assign: { title: "Assign / Reassign Alert", confirm: "Confirm Assign" },
    resolve: { title: "Submit Resolution", confirm: "Submit Resolution" },
    dismiss: { title: "Dismiss Request", confirm: "Submit Dismissal Request" },
    close: { title: "Close & Archive", confirm: "Close & Archive" },
    reopen: { title: "Reopen Alert", confirm: "Confirm Reopen" },
  }[kind];

  function submit() {
    setTried(true);
    if (missing) return;
    onConfirm({ owner, sla, cause, category, summary: text, note: text, reason: text });
  }

  const footer = (
    <>
      <Button variant="outline" className="!rounded-full !border-line !bg-white !text-ink" onClick={onClose}>Cancel</Button>
      <Button variant="primary" className="!rounded-full" onClick={submit}>{config.confirm}</Button>
    </>
  );
  const error = tried && missing;

  return (
    <Modal title={config.title} subtitle={`#${alert.id} · ${alert.branch}`} onClose={onClose} footer={footer} width={560}>
      <div className="flex flex-col gap-4">
        {kind === "assign" && (
          <>
            <p className="text-sm leading-[1.5] text-subtle">Set the accountable owner and response deadline.</p>
            <Field label="Owner*"><Select value={owner} onChange={setOwner} options={owners} /></Field>
            <Field label="SLA*"><Select value={sla} onChange={setSla} options={slaOptions} /></Field>
            <Field label="Instructions"><textarea value={text} onChange={(event) => setText(event.target.value)} className={textareaClass} /></Field>
          </>
        )}

        {kind === "resolve" && (
          <>
            <Field label="Root Cause*"><Select value={cause} onChange={setCause} options={["Duplicate waste log", "Equipment failure", "Supplier price change", "Data sync issue", "Competitor opening", "Other"]} /></Field>
            <Field label="Summary*"><textarea value={text} onChange={(event) => setText(event.target.value)} className={`${textareaClass} ${error ? "!border-danger" : ""}`} /></Field>
            {error && <p className="-mt-3 text-[12px] text-danger">Resolution summary is required</p>}
            <Field label="Evidence">
              <span className={`${inputClass} flex cursor-pointer items-center bg-[#F6F6F6]`}>
                {file || "Attach a file"}
                <input type="file" className="sr-only" onChange={(event) => setFile(event.target.files?.[0]?.name ?? file)} />
              </span>
            </Field>
            <p className="rounded-xl bg-[#F4F5F7] px-4 py-3 text-[12px] leading-[1.5] text-subtle">Sent to the Ops Manager for review. The alert stays open until the resolution is approved.</p>
          </>
        )}

        {kind === "dismiss" && (
          <>
            <p className="text-sm leading-[1.5] text-subtle">Request dismissal only when the alert is invalid or duplicated. The request is subject to review.</p>
            <Field label="Category*"><Select value={category} onChange={setCategory} options={["Duplicate record", "False positive", "Data source error", "Expected seasonal change"]} /></Field>
            <Field label="Reason*">
              <textarea value={text} onChange={(event) => setText(event.target.value)} placeholder="Explain why this alert should be dismissed." aria-invalid={error} className={`${textareaClass} ${error ? "!border-danger" : ""}`} />
            </Field>
            {error && <p className="-mt-3 text-[12px] text-danger">Dismissal reason is required</p>}
          </>
        )}

        {kind === "close" && (
          <>
            <div className="rounded-xl bg-success-soft px-4 py-3 text-sm leading-[1.5] text-ink">
              <p className="font-semibold">Resolution submitted by {alert.resolution?.by ?? alert.assignee ?? ME}</p>
              <p className="mt-1">Root Cause: {alert.resolution?.cause ?? "Duplicate waste log"}</p>
              <p>Summary: {alert.resolution?.summary ?? "Duplicate entry reconciled against POS and inventory records; supporting evidence attached."}</p>
            </div>
            <Field label="Closure Note"><textarea value={text} onChange={(event) => setText(event.target.value)} className={textareaClass} /></Field>
            <p className="text-[12px] leading-[1.5] text-muted">The full audit trail and evidence remain available in the archive.</p>
          </>
        )}

        {kind === "reopen" && (
          <>
            {alert.closure ? (
              <div className="rounded-xl bg-[#F4F5F7] px-4 py-3 text-sm leading-[1.5] text-ink">
                <p className="font-semibold">Previous closure</p>
                <p className="mt-1">Closed · Resolved</p>
                <p>Closed by {alert.closure.by} · {alert.closure.time}</p>
                <p>Closure Note: {alert.closure.note}</p>
              </div>
            ) : (
              <div className="rounded-xl bg-[#F4F5F7] px-4 py-3 text-sm leading-[1.5] text-ink">
                <p className="font-semibold">Submitted resolution</p>
                <p className="mt-1">{alert.resolution?.cause} · by {alert.resolution?.by}</p>
              </div>
            )}
            <Field label="Reopening Reason*">
              <textarea value={text} onChange={(event) => setText(event.target.value)} placeholder="New discrepancies were found during the follow-up inventory reconciliation." aria-invalid={error} className={`${textareaClass} ${error ? "!border-danger" : ""}`} />
            </Field>
            {error && <p className="-mt-3 text-[12px] text-danger">Reopening reason is required</p>}
            <p className="text-[12px] leading-[1.5] text-muted">A reopening reason is mandatory and will be recorded in the audit trail.</p>
          </>
        )}
      </div>
    </Modal>
  );
}
