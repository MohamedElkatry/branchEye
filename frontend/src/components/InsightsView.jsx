import { useState } from "react";
import { useBranches } from "../branches";
import { Button, Card, Filter, KpiCard, Pill, branchFull, downloadCsv, money, useToast } from "./kit";

// Mock AI insights until the insights service exists.
const initialInsights = [
  {
    id: 1,
    type: "Opportunity",
    branch: "Riyadh 01",
    when: "2 hours ago",
    order: 1,
    title: "Optimize Thursday 9–10 PM kitchen staffing to cut prep delays",
    body: "Peak hour orders reached 342 with 12.8 min avg prep time (+2.6 min vs target). Adding 2 line cooks between 8:30 PM and 11:00 PM recovers ~18 abandoned delivery orders per week.",
    impact: "SAR 9,800 / mo",
    area: "Staffing & Peak",
  },
  {
    id: 2,
    type: "Risk",
    branch: "Dammam 01",
    when: "3 hours ago",
    order: 2,
    title: "POS sync outage delaying live revenue & inventory deduction",
    body: "No Foodics POS transactions have been received since 10:15 AM (3 hours). Estimated SAR 6,400 in unrecorded lunch & afternoon sales requiring manual reconciliation.",
    impact: "SAR 6,400 at risk",
    area: "Waste & Inventory",
  },
  {
    id: 3,
    type: "Observation",
    branch: "All branches",
    when: "Yesterday",
    order: 3,
    title: "Double Beef Burger price elasticity supports +SAR 4 adjustment",
    body: "With 1,420 monthly units sold at a 71% margin, a +8.3% price increase from SAR 48 to SAR 52 is projected to retain 96% of order volume across dine-in and delivery.",
    impact: "SAR 16,800 / mo",
    area: "Menu & Pricing",
  },
];

const typeTone = { Opportunity: "success", Risk: "danger", Observation: "info" };
const tabs = { All: null, Opportunities: "Opportunity", Risks: "Risk", Observations: "Observation" };
const impactByType = [
  { name: "Menu & Pricing", value: 34200, color: "#173046" },
  { name: "Staffing & Peak", value: 21800, color: "#4280A7" },
  { name: "Waste & Inventory", value: 17500, color: "#359839" },
];
const sources = [
  ["Foodics POS Feed", "Connected", "text-success"],
  ["ERP Cost Ledger", "Synced 12m ago", "text-muted"],
  ["Shift & Prep Logs", "Live", "text-success"],
];

export default function InsightsView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef, onAskAi }) {
  const { names, records } = useBranches();
  const branchOptions = ["All branches", ...names];
  const [tab, setTab] = useState("All");
  const [sort, setSort] = useState("Sort: Latest");
  const [insights, setInsights] = useState(() => records(initialInsights));
  const [applied, setApplied] = useState(18);
  const [toast, showToast] = useToast();

  const rows = insights
    .filter((item) => !tabs[tab] || item.type === tabs[tab])
    .filter((item) => branch === "All branches" || item.branch === branch || item.branch === "All branches")
    .sort((a, b) => (sort === "Sort: Highest Impact" ? parseInt(b.impact.replace(/\D/g, ""), 10) - parseInt(a.impact.replace(/\D/g, ""), 10) : a.order - b.order));
  const maxImpact = Math.max(...impactByType.map((item) => item.value));

  function remove(id, message) {
    setInsights((list) => list.filter((item) => item.id !== id));
    showToast(message);
  }

  function exportCsv() {
    downloadCsv("insights.csv", [["Type", "Branch", "When", "Title", "Expected Impact"], ...rows.map((item) => [item.type, item.branch, item.when, item.title, item.impact])]);
    showToast("Insights exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <div className="flex gap-1 rounded-xl bg-white/80 p-1" role="tablist" aria-label="Insight type">
          {Object.keys(tabs).map((name) => (
            <button key={name} type="button" role="tab" aria-selected={tab === name} onClick={() => setTab(name)} className={`rounded-lg px-3 py-1.5 text-[12px] font-medium leading-[1.5] ${tab === name ? "bg-primary text-white" : "text-subtle hover:bg-[#F1F1F1]"}`}>
              {name}
            </button>
          ))}
        </div>
        <div className="ml-auto flex gap-3">
          <Filter id="sort" value={sort} options={["Sort: Latest", "Sort: Highest Impact"]} onChange={setSort} openMenu={openMenu} setOpenMenu={setOpenMenu} />
          <Button icon="download" onClick={exportCsv}>
            Export
          </Button>
        </div>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="New Insights" value={insights.length + 9} icon="lightbulb" note="This week · AI generated" tone="muted" />
        <KpiCard label="Est. Savings Opportunities" prefix="SAR" value="73,500" icon="file-dollar" note="/ month · if applied" />
        <KpiCard label="Open Risks" value={insights.filter((item) => item.type === "Risk").length + 3} icon="alert-circle" note="Needs follow-up" tone="down" />
        <KpiCard label="Applied Insights" value={applied} icon="checkmark-circle-01" note="Last 90 days · tracked" tone="up" />
      </section>

      <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[1.9fr_1fr]">
        <div className="flex flex-col gap-4">
          {rows.map((item) => (
            <article key={item.id} className="flex flex-col gap-3 rounded-[20px] bg-white/80 p-5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Pill tone={typeTone[item.type]}>{item.type}</Pill>
                <span className="text-[12px] text-muted">
                  {item.branch === "All branches" ? "All Branches" : branchFull(item.branch)} · {item.when}
                </span>
              </div>
              <h3 className="text-sm font-semibold leading-[1.5] text-ink">{item.title}</h3>
              <p className="text-[12px] leading-[1.6] text-subtle">{item.body}</p>
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span className="rounded-md bg-secondary-soft px-2 py-1 text-[12px] font-medium text-primary">Expected Impact: {item.impact}</span>
                <div className="flex flex-wrap items-center gap-2">
                  <Button variant="primary" icon="sparkle" onClick={onAskAi} className="h-9 px-3 text-[12px]">
                    Ask AI
                  </Button>
                  <Button
                    icon="check"
                    onClick={() => {
                      setApplied((value) => value + 1);
                      remove(item.id, "Insight marked as applied");
                    }}
                    className="h-9 px-3 text-[12px]"
                  >
                    Mark Applied
                  </Button>
                  <button type="button" onClick={() => remove(item.id, "Insight dismissed")} className="px-2 text-[12px] font-medium text-muted hover:text-ink">
                    Dismiss
                  </button>
                </div>
              </div>
            </article>
          ))}
          {rows.length === 0 && <p className="rounded-[20px] bg-white/80 p-8 text-center text-[12px] text-muted">No insights in this view.</p>}
        </div>

        <div className="flex flex-col gap-6">
          <Card title="Impact by Type">
            <ul className="flex flex-col gap-3">
              {impactByType.map((item) => (
                <li key={item.name} className="flex flex-col gap-1.5 text-[12px] leading-[1.5]">
                  <span className="flex justify-between">
                    <span className="text-ink">{item.name}</span>
                    <span className="text-subtle">SAR {money(item.value)}</span>
                  </span>
                  <span className="h-1.5 overflow-hidden rounded-full bg-[#E3ECF2]">
                    <span className="block h-full rounded-full" style={{ width: `${(item.value / maxImpact) * 100}%`, backgroundColor: item.color }} />
                  </span>
                </li>
              ))}
            </ul>
          </Card>
          <Card title="Insight Source">
            <p className="text-[12px] leading-[1.6] text-muted">Insights are synthesized hourly from Foodics POS, ERP inventory movements, and branch shift logs.</p>
            <ul className="mt-3 flex flex-col gap-2 text-[12px] leading-[1.5]">
              {sources.map(([name, state, tone]) => (
                <li key={name} className="flex justify-between">
                  <span className="font-medium text-ink">{name}</span>
                  <span className={tone}>{state}</span>
                </li>
              ))}
            </ul>
            <Button icon="plus" className="mt-4 w-full" onClick={() => showToast("Data source settings are managed by IT")}>
              Configure Data Sources
            </Button>
          </Card>
        </div>
      </section>
      {toast}
    </div>
  );
}
