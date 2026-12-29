import { useBranches } from "../branches";
import { Button, Card, Filter, Legend, LineChart, Progress, Table, branchFull, downloadCsv, td as tdBase, tr, useToast } from "./kit";

const td = `${tdBase} whitespace-nowrap`;

// Mock P&L figures (SAR) until the Odoo ledger feed is connected.
const mockPnl = [
  { name: "Riyadh 01", net: 1340200, cogs: 402060, waste: 16420, opex: 652000 },
  { name: "Jeddah 01", net: 1120400, cogs: 347320, waste: 13180, opex: 554100 },
  { name: "Riyadh 02", net: 894100, cogs: 277170, waste: 11050, opex: 448600 },
  { name: "Dammam 01", net: 600248, cogs: 187620, waste: 8270, opex: 313223 },
];
const GROSS_RATIO = 4182400 / 3954948; // gross sales per net sales riyal

const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const trend = {
  net: [3.42, 3.5, 3.46, 3.6, 3.58, 3.66, 3.62, 3.74, 3.8, 3.78, 3.88, 3.95],
  cogs: [1.06, 1.08, 1.07, 1.1, 1.11, 1.12, 1.11, 1.14, 1.16, 1.17, 1.19, 1.21],
  profit: [0.58, 0.6, 0.59, 0.62, 0.61, 0.64, 0.63, 0.66, 0.68, 0.67, 0.7, 0.72],
};

const wasteReasons = [
  ["Overproduction", 41],
  ["Expiration", 27],
  ["Spoilage", 18],
  ["Customer Return", 9],
];
const wastedItems = [
  ["Brioche Burger Bun", 6240],
  ["Wagyu Beef Patty", 5180],
  ["Fresh Romaine Lettuce", 3940],
  ["Heavy Cream 35%", 2810],
];
const priceChanges = [
  ["Burger Patty 150g", 6.4],
  ["Cheddar Cheese", 3.8],
  ["Truffle Oil", 5.1],
  ["French Fries (Cut)", -1.5],
];

const sar = (value) => `SAR ${Math.round(value).toLocaleString("en-US")}`;
const neg = (value) => `−SAR ${Math.round(value).toLocaleString("en-US")}`;
const profitOf = (row) => row.net - row.cogs - row.waste - row.opex;
const pct = (value, of, digits = 1) => `${(of ? (value / of) * 100 : 0).toFixed(digits)}%`;

function sum(rows) {
  return rows.reduce((acc, row) => ({ net: acc.net + row.net, cogs: acc.cogs + row.cogs, waste: acc.waste + row.waste, opex: acc.opex + row.opex }), { net: 0, cogs: 0, waste: 0, opex: 0 });
}

export default function FinancialsView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const { names, figures } = useBranches();
  const [toast, showToast] = useToast();
  const branchOptions = ["All branches", ...names];
  const branchPnl = figures(mockPnl);
  const scope = branch === "All branches" ? branchPnl : branchPnl.filter((row) => row.name === branch);
  const total = sum(scope);
  const gross = total.net * GROSS_RATIO;
  const profit = profitOf(total);

  const steps = [
    { label: "Gross Sales", value: gross, color: "#173046" },
    { label: "Discounts & Returns", value: -(gross - total.net), color: "#BF7200" },
    { label: "Net Sales", value: total.net, color: "#173046" },
    { label: `Recipe COGS (${pct(total.cogs, total.net)})`, value: -total.cogs, color: "#4280A7" },
    { label: `Waste (${pct(total.waste, total.net, 2)})`, value: -total.waste, color: "#B00020" },
    { label: "Operating Expenses", value: -total.opex, color: "#4280A7" },
    { label: "Est. Operating Profit", value: profit, color: "#359839" },
  ];

  function exportReport() {
    const rows = [...branchPnl, { name: "Total Network", ...sum(branchPnl) }];
    downloadCsv("financials.csv", [
      ["Branch", "Net Sales", "Recipe COGS", "Waste", "Operating Expenses", "Operating Profit", "Margin %"],
      ...rows.map((row) => [row.name === "Total Network" ? row.name : branchFull(row.name), row.net, row.cogs, row.waste, row.opex, profitOf(row), pct(profitOf(row), row.net)]),
    ]);
    showToast("Financial report exported successfully");
  }

  const tableRows = [...branchPnl, { name: "Total Network", ...sum(branchPnl), total: true }];

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Button icon="download" onClick={exportReport} className="ml-auto">
          Export Report
        </Button>
      </div>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[1fr_1fr]">
        <Card title="From Sales to Profit (P&L Waterfall)" subtitle={branch === "All branches" ? undefined : branchFull(branch)}>
          <ul className="flex flex-col gap-2.5">
            {steps.map((step) => (
              <li key={step.label} className="grid grid-cols-[150px_1fr_120px] items-center gap-3 text-[12px] leading-[1.5]">
                <span className="truncate text-ink">{step.label}</span>
                <Progress value={gross ? (Math.abs(step.value) / gross) * 100 : 0} color={step.color} className="h-2.5 w-full" />
                <span className={`text-right font-medium ${step.value < 0 ? "text-danger" : step.color === "#359839" ? "text-success" : "text-ink"}`}>{step.value < 0 ? neg(-step.value) : sar(step.value)}</span>
              </li>
            ))}
          </ul>
          <div className="mt-5 grid grid-cols-2 gap-3">
            <div className="rounded-xl bg-secondary-soft/60 px-4 py-3">
              <p className="text-[12px] text-muted">Operating Margin</p>
              <p className="text-lg font-semibold text-success">{pct(profit, total.net)}</p>
            </div>
            <div className="rounded-xl bg-secondary-soft/60 px-4 py-3">
              <p className="text-[12px] text-muted">Food Cost %</p>
              <p className="text-lg font-semibold text-ink">{pct(total.cogs, total.net)}</p>
            </div>
          </div>
        </Card>

        <Card
          title="Last 12 Months"
          action={
            <Legend
              items={[
                ["Net Sales", "#173046"],
                ["COGS", "#4280A7"],
                ["Operating Profit", "#359839"],
              ]}
            />
          }
        >
          <LineChart
            lines={[
              { values: trend.net, color: "#173046" },
              { values: trend.cogs, color: "#4280A7" },
              { values: trend.profit, color: "#359839" },
            ]}
            labels={months}
            height={240}
            format={(value) => `${value.toFixed(1)}M`}
          />
        </Card>
      </section>

      <Card title="Costs by Branch">
        <Table head={["Branch", "Net Sales", "Recipe COGS", "Waste", "Operating Expenses", "Operating Profit", "Margin %"]} minWidth={820}>
          {tableRows.map((row) => {
            const rowProfit = profitOf(row);
            const active = branch !== "All branches" && row.name === branch;
            return (
              <tr key={row.name} className={`${tr} ${row.total ? "font-semibold" : ""} ${active ? "bg-secondary-soft/40" : ""}`}>
                <td className={`${td} ${row.total ? "" : "font-medium"}`}>{row.total ? row.name : branchFull(row.name)}</td>
                <td className={td}>{sar(row.net)}</td>
                <td className={td}>{sar(row.cogs)}</td>
                <td className={td}>{sar(row.waste)}</td>
                <td className={td}>{sar(row.opex)}</td>
                <td className={`${td} text-success`}>{sar(rowProfit)}</td>
                <td className={`${td} text-success`}>{pct(rowProfit, row.net)}</td>
              </tr>
            );
          })}
        </Table>
      </Card>

      <section className="grid grid-cols-1 gap-6 md:grid-cols-3">
        <Card title="Waste by Reason">
          <ul className="flex flex-col gap-3">
            {wasteReasons.map(([label, value]) => (
              <li key={label} className="flex flex-col gap-1.5">
                <div className="flex justify-between text-[12px] leading-[1.5]">
                  <span className="text-ink">{label}</span>
                  <span className="text-muted">{value}%</span>
                </div>
                <Progress value={value} color="#173046" className="w-full" />
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Top Wasted Items">
          <ul className="flex flex-col gap-3 text-[12px] leading-[1.5]">
            {wastedItems.map(([label, value]) => (
              <li key={label} className="flex justify-between gap-3">
                <span className="text-ink">{label}</span>
                <span className="font-medium text-danger">{sar(value)}</span>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Ingredient Price Changes">
          <ul className="flex flex-col gap-3 text-[12px] leading-[1.5]">
            {priceChanges.map(([label, value]) => (
              <li key={label} className="flex justify-between gap-3">
                <span className="text-ink">{label}</span>
                <span className={`font-medium ${value > 0 ? "text-danger" : "text-success"}`}>
                  {value > 0 ? "+" : "−"}
                  {Math.abs(value)}%
                </span>
              </li>
            ))}
          </ul>
        </Card>
      </section>
      {toast}
    </div>
  );
}
