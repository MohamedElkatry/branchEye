import { useState } from "react";
import { directory } from "./BranchesView";
import { Button, Card, Filter, KpiCard, Modal, Pill, Progress, SearchBox, Table, downloadCsv, inputClass, td, tr, useToast, Field } from "./kit";

// Mock stock until the ERP inventory feed is connected.
const stock = [
  { item: "Wagyu Beef Patty", category: "Proteins & Meat", unit: "kg", qty: 18, min: 35, cover: 2.1, counted: "Today" },
  { item: "Brioche Burger Bun", category: "Dry Goods & Buns", unit: "pcs", qty: 0, min: 250, cover: 0, counted: "Today" },
  { item: "Cheddar Cheese", category: "Dairy & Cheese", unit: "kg", qty: 42, min: 20, cover: 8.4, counted: "1d ago" },
  { item: "Truffle Oil", category: "Produce & Sauces", unit: "L", qty: 4, min: 10, cover: 1.8, counted: "2d ago" },
  { item: "French Fries (Cut)", category: "Produce & Sauces", unit: "kg", qty: 145, min: 80, cover: 7.2, counted: "Today" },
  { item: "Fresh Romaine", category: "Produce & Sauces", unit: "kg", qty: 12, min: 15, cover: 1.5, counted: "Today" },
];

const expiring = [
  { item: "Fresh Romaine Lettuce", amount: "12 kg", when: "Expires Tomorrow", tone: "danger" },
  { item: "Heavy Cream 35%", amount: "18 L", when: "Expires in 2 days", tone: "warning" },
  { item: "Brioche Dough Batch #14", amount: "24 kg", when: "Expires in 3 days", tone: "warning" },
];

const byCategory = [
  { label: "Proteins & Meat", value: 248500, color: "#173046" },
  { label: "Dairy & Cheese", value: 142100, color: "#4280A7" },
  { label: "Dry Goods & Buns", value: 124900, color: "#359839" },
  { label: "Produce & Sauces", value: 96800, color: "#A0662B" },
];

const statusOf = (row) => (row.qty === 0 ? ["Out of Stock", "danger"] : row.qty < row.min ? ["Low", "warning"] : ["Sufficient", "success"]);

const branchLabel = (item) => `${item.name} - ${item.district}`;
const branchOptions = ["All branches", ...directory.map((item) => item.name)];
const categoryOptions = ["All Categories", ...byCategory.map((item) => item.label)];

function StocktakeModal({ onClose, onSubmit }) {
  const [branch, setBranch] = useState(branchLabel(directory[3]));
  const [lines, setLines] = useState([
    { item: "Wagyu Beef Patty", unit: "kg", system: 20, actual: "18" },
    { item: "Brioche Burger Bun", unit: "pcs", system: 12, actual: "0" },
    { item: "Cheddar Cheese", unit: "kg", system: 42, actual: "42" },
  ]);
  const setActual = (index, value) => setLines((current) => current.map((line, i) => (i === index ? { ...line, actual: value } : line)));

  return (
    <Modal title="New Stocktake" onClose={onClose} width={520} gap={20}>
      <form
        className="flex flex-col gap-5"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit(branch);
        }}
      >
        <Field label="Branch">
          <select value={branch} onChange={(event) => setBranch(event.target.value)} className={inputClass}>
            {directory.map((item) => (
              <option key={item.name}>{branchLabel(item)}</option>
            ))}
          </select>
        </Field>
        <Table head={["Item", "System Qty", "Actual Count", "Variance"]} minWidth={460}>
          {lines.map((line, index) => {
            const variance = line.actual === "" ? null : Number(line.actual) - line.system;
            return (
              <tr key={line.item} className={tr}>
                <td className={`${td} font-medium`}>
                  {line.item} ({line.unit})
                </td>
                <td className={td}>{line.system}</td>
                <td className={td}>
                  <input
                    type="number"
                    min="0"
                    value={line.actual}
                    onChange={(event) => setActual(index, event.target.value)}
                    aria-label={`Actual count for ${line.item}`}
                    className="h-9 w-20 rounded-lg border border-line px-2 text-[12px] outline-none focus:border-secondary"
                  />
                </td>
                <td className={`${td} font-medium ${variance < 0 ? "text-danger" : variance > 0 ? "text-success" : ""}`}>
                  {variance === null ? "—" : `${variance > 0 ? "+" : ""}${variance} ${line.unit}`}
                </td>
              </tr>
            );
          })}
        </Table>
        <Button type="submit" variant="primary" className="w-full">
          Submit Stocktake
        </Button>
      </form>
    </Modal>
  );
}

// Inventory Levels cells: 4px padding and no wrapping, as in Figma.
const cell = `${td} !px-1 whitespace-nowrap`;

export default function InventoryView({ branch, setBranch, openMenu, setOpenMenu, menusRef }) {
  const [category, setCategory] = useState("All Categories");
  const [query, setQuery] = useState("");
  const [stocktake, setStocktake] = useState(false);
  const [toast, showToast] = useToast();

  const text = query.trim().toLowerCase();
  const rows = stock.filter((row) => (category === "All Categories" || row.category === category) && (!text || row.item.toLowerCase().includes(text)));
  const maxCategory = Math.max(...byCategory.map((item) => item.value));

  function exportCsv() {
    downloadCsv("inventory.csv", [["Item", "Unit", "Qty", "Min", "Status", "Days of Cover", "Last Counted"], ...rows.map((row) => [row.item, row.unit, row.qty, row.min, statusOf(row)[0], row.cover, row.counted])]);
    showToast("Inventory exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="category" value={category} options={categoryOptions} onChange={setCategory} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <SearchBox value={query} onChange={setQuery} placeholder="Search item..." className="w-full sm:w-[240px]" />
        <div className="ml-auto flex gap-3">
          <Button icon="plus" onClick={() => setStocktake(true)}>
            New Stocktake
          </Button>
          <Button icon="download" onClick={exportCsv}>
            Export
          </Button>
        </div>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Inventory Value" prefix="SAR" value="612,300" icon="file-dollar" note="▼ 4.2% vs last week" tone="up" />
        <KpiCard label="Below Minimum" value="7" unit="items" icon="alert-circle" note="2 out of stock" tone="down" />
        <KpiCard label="Expiring Soon" value="5" unit="items" icon="calendar-03" note="Within 3 days · FIFO alert" tone="warn" />
        <KpiCard label="Days of Cover" value="6.5" unit="days" icon="layers-01" note="Avg based on consumption" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[671fr_479fr]">
        <Card title="Inventory Levels">
          <Table head={["Item", "Unit", "Qty", "Min", "Status", "Cover", "Counted", "Action"]} minWidth={510} compact widths={["20%", "7.7%", "10%", "10%", "15.7%", "10.6%", "11.2%", "14.8%"]}>
            {rows.map((row) => {
              const [status, tone] = statusOf(row);
              return (
                <tr key={row.item} className={tr}>
                  <td className={`${cell} font-medium`}>{row.item}</td>
                  <td className={cell}>{row.unit}</td>
                  <td className={cell}>{row.qty}</td>
                  <td className={cell}>{row.min}</td>
                  <td className={cell}>
                    <Pill tone={tone}>{status}</Pill>
                  </td>
                  <td className={cell}>{row.cover}d</td>
                  <td className={cell}>{row.counted}</td>
                  <td className={cell}>
                    <Button className="!h-9 !bg-white !px-2 hover:!bg-[#F8F6F6]" onClick={() => showToast(`Purchase request drafted for ${row.item}`)}>
                      Create PR
                    </Button>
                  </td>
                </tr>
              );
            })}
            {!rows.length && (
              <tr>
                <td colSpan={8} className={`${td} py-8 text-center text-muted`}>
                  No items match your filters.
                </td>
              </tr>
            )}
          </Table>
        </Card>

        {/* Figma groups this column in one white block with square corners. */}
        <div className="flex flex-col gap-6 bg-white">
          <Card flat title="Expiring Soon (FIFO Priority)">
            {/* Figma: one line per item ("name · amount") with the pill on the right. */}
            <ul className="flex flex-col gap-3.5">
              {expiring.map((row) => (
                <li key={row.item} className="flex items-center justify-between gap-3">
                  <p className="text-[12px] leading-[1.5] text-ink">{row.item} · {row.amount}</p>
                  <Pill tone={row.tone}>{row.when}</Pill>
                </li>
              ))}
            </ul>
          </Card>
          <Card flat title="Inventory Value by Category">
            <ul className="flex flex-col gap-3.5">
              {byCategory.map((row) => (
                <li key={row.label} className="flex flex-col gap-1.5">
                  <div className="flex justify-between text-[12px] leading-[1.5]">
                    <span className="text-ink">{row.label}</span>
                    <span className="font-medium text-ink">SAR {row.value.toLocaleString("en-US")}</span>
                  </div>
                  <Progress value={(row.value / maxCategory) * 100} color={row.color} className="w-full" />
                </li>
              ))}
            </ul>
          </Card>
        </div>
      </section>

      {stocktake && (
        <StocktakeModal
          onClose={() => setStocktake(false)}
          onSubmit={(name) => {
            setStocktake(false);
            showToast(`Stocktake submitted for ${name}`);
          }}
        />
      )}
      {toast}
    </div>
  );
}
