import { useState } from "react";
import { useBranches } from "../branches";
import { formatTarget, targetNote, useTargets } from "../targets";
import { Button, Card, Filter, KpiCard, Pill, Table, downloadCsv, td, tdLg, tr, useToast } from "./kit";

// Mock menu data until POS item sales + ERP recipe costs arrive.
const menu = [
  { name: "Double Beef Burger", category: "Burgers", price: 48, cost: 14, sold: 1420 },
  { name: "Crispy Chicken Fries", category: "Sides", price: 24, cost: 11, sold: 1890 },
  { name: "Truffle Wagyu Slider", category: "Burgers", price: 62, cost: 19, sold: 310 },
  { name: "Classic Caesar Salad", category: "Salads", price: 34, cost: 18, sold: 195 },
  { name: "Chicken Shawarma Wrap", category: "Wraps", price: 32, cost: 10, sold: 1260 },
  { name: "Iced Spanish Latte", category: "Beverages", price: 24, cost: 9, sold: 2210 },
  { name: "Lamb Mandi", category: "Mains", price: 78, cost: 31, sold: 420 },
  { name: "Falafel Wrap", category: "Wraps", price: 18, cost: 8, sold: 940 },
];

const suggestions = [
  { name: "Double Beef Burger", current: 48, suggested: 52, reason: "High demand elasticity; +4 SAR preserves 96% volume", impact: 16800 },
  { name: "Crispy Chicken Fries", current: 24, suggested: 26, reason: "Workhorse item; ingredient cost rose +6% this quarter", impact: 7560 },
  { name: "Truffle Wagyu Slider", current: 62, suggested: 56, reason: "High margin, low trial; lower entry price boosts conversion", impact: 4200 },
];

const margin = (item) => ((item.price - item.cost) / item.price) * 100;
const avgSold = menu.reduce((sum, item) => sum + item.sold, 0) / menu.length;
const avgMargin = menu.reduce((sum, item) => sum + margin(item), 0) / menu.length;

// Menu engineering: popularity (sold qty) vs profitability (margin %).
function classify(item) {
  const popular = item.sold >= avgSold;
  const profitable = margin(item) >= avgMargin;
  if (popular && profitable) return "Star";
  if (popular) return "Workhorse";
  if (profitable) return "Puzzle";
  return "Dog";
}

const classes = {
  Star: { tone: "success", mark: "★", color: "#359839", label: "Stars" },
  Workhorse: { tone: "info", mark: "", color: "#4280A7", label: "Workhorses" },
  Puzzle: { tone: "warning", mark: "?", color: "#BF7200", label: "Puzzles" },
  Dog: { tone: "danger", mark: "×", color: "#B00020", label: "Dogs" },
};

const categoryOptions = ["All Categories", ...new Set(menu.map((item) => item.category))];

function Matrix({ items }) {
  const maxSold = Math.max(...items.map((item) => item.sold));
  return (
    <div className="relative h-full min-h-[230px] rounded-xl border border-line" role="img" aria-label="Menu matrix: popularity against profitability">
      <span className="absolute inset-y-0 left-1/2 border-l border-line" />
      <span className="absolute inset-x-0 top-1/2 border-t border-line" />
      <span className="absolute left-2 top-2 text-[11px] font-medium text-warning">Puzzles ?</span>
      <span className="absolute right-2 top-2 text-[11px] font-medium text-success">Stars ★</span>
      <span className="absolute bottom-2 left-2 text-[11px] font-medium text-danger">Dogs ×</span>
      <span className="absolute bottom-2 right-2 text-[11px] font-medium text-secondary">Workhorses</span>
      {items.map((item) => {
        // x = popularity around the average, y = margin around the average
        const x = 50 + ((item.sold - avgSold) / maxSold) * 80;
        const y = 50 - (margin(item) - avgMargin) * 1.6;
        return (
          <span
            key={item.name}
            title={`${item.name} · ${item.sold} sold · ${margin(item).toFixed(0)}% margin`}
            className="absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full"
            style={{ left: `${Math.min(94, Math.max(6, x))}%`, top: `${Math.min(88, Math.max(12, y))}%`, backgroundColor: classes[classify(item)].color }}
          />
        );
      })}
    </div>
  );
}

const plateCostNote = (actual, target) =>
  target ? { note: `${actual > target ? "+" : ""}${(actual - target).toFixed(1)} pts vs target ${formatTarget(target)}`, tone: actual > target ? "down" : "up" } : targetNote(actual, target);

export default function MenuEngineeringView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const { names } = useBranches();
  const targets = useTargets();
  const branchOptions = ["All branches", ...names];
  const [category, setCategory] = useState("All Categories");
  const [tab, setTab] = useState("All");
  const [toast, showToast] = useToast();

  const inCategory = menu.filter((item) => category === "All Categories" || item.category === category);
  const rows = inCategory.filter((item) => tab === "All" || classes[classify(item)].label === tab);
  const best = [...menu].sort((a, b) => margin(b) - margin(a))[0];

  function exportCsv() {
    downloadCsv("menu-engineering.csv", [["Item", "Category", "Price", "Cost", "Margin %", "Sold Qty", "Classification"], ...inCategory.map((item) => [item.name, item.category, item.price, item.cost, margin(item).toFixed(0), item.sold, classify(item)])]);
    showToast("Menu engineering report exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="category" value={category} options={categoryOptions} onChange={setCategory} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Button icon="download" onClick={exportCsv} className="ml-auto">
          Export
        </Button>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Active Items" value="64" icon="layers-01" note="3 new this month" tone="up" />
        <KpiCard label="Avg Plate Cost" value="31.4%" icon="estimate-01" {...plateCostNote(31.4, targets.foodCostPercent)} />
        <KpiCard label="Highest Margin Item" value={best.name} icon="chart-analysis" note={`${margin(best).toFixed(0)}% margin`} tone="up" />
        <KpiCard label="Underperforming Items" value="9" icon="alert-circle" note="Below avg profit & orders" tone="warn" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[1.45fr_1fr]">
        <Card
          title="All Items"
          action={
            <div className="inline-flex flex-wrap gap-1 rounded-lg bg-[#ECF2F6] p-[3px]" role="tablist" aria-label="Classification">
              {["All", "Stars", "Workhorses", "Puzzles", "Dogs"].map((name) => (
                <button
                  key={name}
                  type="button"
                  role="tab"
                  aria-selected={tab === name}
                  onClick={() => setTab(name)}
                  className={`h-7 rounded-md bg-white px-2.5 text-[12px] leading-[1.5] ${tab === name ? "font-medium text-primary" : "text-muted hover:text-ink"}`}
                >
                  {name}
                </button>
              ))}
            </div>
          }
        >
          <div className="max-h-[244px] overflow-y-auto">
          <Table head={["Item", "Category", "Price", "Cost", "Margin %", "Sold Qty", "Classification"]} minWidth={580}>
            {rows.map((item) => {
              const kind = classify(item);
              return (
                <tr key={item.name} className={tr}>
                  <td className={`${td} font-medium`}>{item.name}</td>
                  <td className={td}>{item.category}</td>
                  <td className={`${td} whitespace-nowrap`}>SAR {item.price}</td>
                  <td className={`${td} whitespace-nowrap`}>SAR {item.cost}</td>
                  <td className={td}>{margin(item).toFixed(0)}%</td>
                  <td className={td}>{item.sold.toLocaleString("en-US")}</td>
                  <td className={td}>
                    <Pill tone={classes[kind].tone}>
                      {kind} {classes[kind].mark}
                    </Pill>
                  </td>
                </tr>
              );
            })}
            {rows.length === 0 && (
              <tr>
                <td colSpan={7} className="py-8 text-center text-[12px] text-muted">
                  No items in this group.
                </td>
              </tr>
            )}
          </Table>
          </div>
        </Card>

        <Card title="Menu Matrix" action={<span className="text-[12px] text-muted">Popularity vs Profitability</span>} bodyClassName="flex-1">
          <Matrix items={inCategory} />
        </Card>
      </section>

      <Card title="Price Adjustment Suggestions">
        <Table head={["Item", "Current Price", "Suggested Price", "Reason", "Monthly Impact"]} minWidth={720}>
          {suggestions.map((item) => (
            <tr key={item.name} className={tr}>
              <td className={`${tdLg} whitespace-nowrap font-medium`}>{item.name}</td>
              <td className={`${tdLg} whitespace-nowrap`}>SAR {item.current}</td>
              <td className={`${tdLg} whitespace-nowrap`}>SAR {item.suggested}</td>
              <td className={`${tdLg} whitespace-nowrap text-subtle`}>{item.reason}</td>
              <td className={`${tdLg} whitespace-nowrap font-medium text-success`}>+SAR {item.impact.toLocaleString("en-US")}</td>
            </tr>
          ))}
        </Table>
      </Card>
      {toast}
    </div>
  );
}
