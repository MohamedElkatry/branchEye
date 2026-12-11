import { useState } from "react";
import { directory } from "./BranchesView";
import { Button, Card, Drawer, Field, Filter, KpiCard, Modal, Pill, Table, Tabs, UploadBox, branchFull, downloadCsv, inputClass, td as tdBase, tr, useToast } from "./kit";

const td = `${tdBase} whitespace-nowrap !px-2.5`;

// Mock purchase orders until the ERP purchasing module is connected.
const initialOrders = [
  { id: "PO-4091", supplier: "Almarai Supply", branch: "Riyadh 01", pr: "PR-1039", value: 24800, expected: "Today", status: "Sent", ordered: 400 },
  { id: "PO-4090", supplier: "Najd Meats", branch: "Jeddah 01", pr: "PR-1037", value: 38400, expected: "2d overdue", status: "Overdue", ordered: 320 },
  { id: "PO-4089", supplier: "Gulf Bakery", branch: "Riyadh 02", pr: "PR-1036", value: 12600, expected: "Today", status: "Partial", ordered: 600 },
  { id: "PO-4088", supplier: "Fresh Farms", branch: "Dammam 01", pr: "PR-1034", value: 19200, expected: "Yesterday", status: "Received", ordered: 250 },
  { id: "PO-4087", supplier: "Saudi Dairy", branch: "Riyadh 01", pr: "PR-1032", value: 15900, expected: "Tomorrow", status: "Sent", ordered: 180 },
];

const poLines = [
  { item: "Wagyu Beef Patty", qty: "120 kg", value: 14400 },
  { item: "Striploin Steak", qty: "65 kg", value: 10400 },
];

const prLines = {
  "PR-1040": [
    { item: "Wagyu Beef Patty", qty: "60 kg", value: 7200 },
    { item: "Brioche Burger Bun", qty: "600 pcs", value: 2400 },
  ],
  "PR-1041": [
    { item: "Cheddar Cheese", qty: "40 kg", value: 2880 },
    { item: "Truffle Oil", qty: "12 L", value: 1020 },
  ],
};

const statusTone = { Sent: "info", Overdue: "danger", Partial: "warning", Received: "success", Draft: "neutral", Cancelled: "neutral" };
const tabs = ["All", "Draft", "Sent", "Partially Received", "Received", "Cancelled"];
const tabStatus = { Draft: ["Draft"], Sent: ["Sent", "Overdue"], "Partially Received": ["Partial"], Received: ["Received"], Cancelled: ["Cancelled"] };
const suppliers = ["Almarai Supply", "Najd Meats", "Gulf Bakery", "Fresh Farms", "Saudi Dairy", "National Meat Co."];
const supplierOptions = ["All Suppliers", ...suppliers];
const branchOptions = ["All branches", ...directory.map((item) => item.name)];
const sar = (value) => `SAR ${Math.round(value).toLocaleString("en-US")}`;

function ReceiveForm({ order, onConfirm, compact }) {
  const [received, setReceived] = useState(String(Math.round(order.ordered * 0.9)));
  const variance = (Number(received) || 0) - order.ordered;
  // Figma stat tiles: 74px tall, #ECF2F6, 12px label and 16px value.
  const tile = "flex flex-col gap-1 rounded-[16px] bg-[#ECF2F6] p-3.5";
  return (
    <div className={`flex flex-col ${compact ? "gap-4" : "gap-[18px]"}`}>
      {compact ? (
        <dl className="flex flex-col gap-2 text-[12px] leading-[1.5]">
          <div className="flex justify-between">
            <dt className="text-muted">Ordered Qty</dt>
            <dd className="font-medium text-ink">{order.ordered}</dd>
          </div>
          <div className="flex items-center justify-between">
            <dt className="text-muted">Received Qty</dt>
            <dd>
              <input type="number" min="0" value={received} onChange={(event) => setReceived(event.target.value)} aria-label="Received quantity" className="h-7 w-20 rounded-md border border-line px-2 text-right font-medium text-ink outline-none focus:border-secondary" />
            </dd>
          </div>
          <div className="flex justify-between">
            <dt className="text-muted">Variance</dt>
            <dd className={`font-medium ${variance < 0 ? "text-danger" : "text-ink"}`}>{variance > 0 ? `+${variance}` : variance}</dd>
          </div>
        </dl>
      ) : (
        <div className="grid grid-cols-3 gap-3">
          <div className={tile}>
            <span className="text-[12px] leading-[1.5] text-muted">Ordered Qty</span>
            <span className="text-base font-semibold leading-[1.5] text-ink">{order.ordered}</span>
          </div>
          <label className={tile}>
            <span className="text-[12px] leading-[1.5] text-muted">Received Qty</span>
            <input type="number" min="0" value={received} onChange={(event) => setReceived(event.target.value)} className="h-6 w-full bg-transparent text-base font-semibold leading-[1.5] text-ink outline-none" />
          </label>
          <div className={tile}>
            <span className="text-[12px] leading-[1.5] text-muted">Variance</span>
            <span className={`text-base font-semibold leading-[1.5] ${variance < 0 ? "text-danger" : "text-ink"}`}>{variance > 0 ? `+${variance}` : variance}</span>
          </div>
        </div>
      )}
      <UploadBox label="Upload Delivery Invoice" hint="PDF, PNG, JPG up to 10 MB" accept="application/pdf,image/png,image/jpeg" />
      <Button variant="primary" icon="check" className="w-full" onClick={() => onConfirm(Number(received) || 0)}>
        Confirm Receipt
      </Button>
    </div>
  );
}

function CreatePoModal({ onClose, onCreate }) {
  const [source, setSource] = useState("pr");
  const [pr, setPr] = useState("PR-1040");
  const [supplier, setSupplier] = useState("National Meat Co.");
  const [branch, setBranch] = useState("Riyadh 01");
  const [date, setDate] = useState("2026-12-09");
  const items = source === "pr" ? prLines[pr] : [];
  const total = items.reduce((sum, row) => sum + row.value, 0);

  return (
    <Modal
      title="Create Purchase Order"
      onClose={onClose}
      width={640}
      footer={
        <>
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" icon="arrowRight" onClick={() => onCreate({ supplier, branch, pr: source === "pr" ? pr : "—", value: total || 8000 })}>
            Create & Send PO
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <div className="flex gap-5 text-[12px] font-medium text-ink" role="radiogroup" aria-label="Source">
          {[
            ["pr", "From Approved PR"],
            ["scratch", "From Scratch"],
          ].map(([value, label]) => (
            <label key={value} className="inline-flex cursor-pointer items-center gap-2">
              <input type="radio" name="po-source" checked={source === value} onChange={() => setSource(value)} className="accent-primary" />
              {label}
            </label>
          ))}
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Select PR">
            <select value={pr} onChange={(event) => setPr(event.target.value)} disabled={source !== "pr"} className={`${inputClass} disabled:bg-[#F6F6F6] disabled:text-muted`}>
              {Object.keys(prLines).map((id) => (
                <option key={id}>{id}</option>
              ))}
            </select>
          </Field>
          <Field label="Supplier">
            <select value={supplier} onChange={(event) => setSupplier(event.target.value)} className={inputClass}>
              {suppliers.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </Field>
          <Field label="Branch">
            <select value={branch} onChange={(event) => setBranch(event.target.value)} className={inputClass}>
              {directory.map((item) => (
                <option key={item.name} value={item.name}>
                  {branchFull(item.name)}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Expected Delivery Date">
            <input type="date" value={date} onChange={(event) => setDate(event.target.value)} className={inputClass} />
          </Field>
        </div>
        {items.length ? (
          <ul className="flex flex-col">
            {items.map((row) => (
              <li key={row.item} className="grid h-[55px] grid-cols-[310fr_140fr_140fr] items-center border-b border-line/70 px-1.5 text-[12px] leading-[1.5] text-ink">
                <span>{row.item}</span>
                <span>{row.qty}</span>
                <span>{sar(row.value)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rounded-xl bg-[#F6F6F6] px-3 py-3 text-[12px] text-muted">Items can be added after the draft is created.</p>
        )}
      </div>
    </Modal>
  );
}

function PoDrawer({ order, onClose, onReceive, onRemind }) {
  return (
    <Drawer
      title={order.id}
      onClose={onClose}
      width={560}
      header={
        <div className="flex items-center gap-3">
          <h2 className="text-base font-semibold leading-[1.5] text-ink">{order.id}</h2>
          <Pill tone={statusTone[order.status]}>{order.status}</Pill>
        </div>
      }
      footer={
        <div className="flex w-full flex-wrap justify-end gap-2">
          {order.status !== "Received" && (
            <Button icon="box" onClick={onReceive}>
              Receive Items
            </Button>
          )}
          {order.status !== "Received" && (
            <Button icon="alert" onClick={onRemind}>
              Remind Supplier
            </Button>
          )}
          <Button icon="file" onClick={() => window.print()}>
            Print PDF
          </Button>
        </div>
      }
    >
      <div className="flex flex-col gap-5">
        <dl className="flex flex-col gap-2 rounded-xl bg-secondary-soft/50 p-4 text-[12px] leading-[1.5]">
          {[
            ["Supplier", order.supplier],
            ["Branch", branchFull(order.branch)],
            ["Expected Delivery", order.expected],
            ["Total Value", sar(order.value)],
          ].map(([label, value]) => (
            <div key={label} className="flex justify-between gap-4">
              <dt className="text-muted">{label}</dt>
              <dd className="font-medium text-ink">{value}</dd>
            </div>
          ))}
        </dl>
        <ul className="flex flex-col">
          {poLines.map((row) => (
            <li key={row.item} className="grid grid-cols-[1fr_90px_90px] border-b border-line/70 py-3 text-[12px] leading-[1.5]">
              <span className="font-medium text-ink">{row.item}</span>
              <span className="text-muted">{row.qty}</span>
              <span className="text-right text-ink">{sar((row.value * order.value) / 24800)}</span>
            </li>
          ))}
        </ul>
      </div>
    </Drawer>
  );
}

export default function PurchaseOrdersView({ branch, setBranch, openMenu, setOpenMenu, menusRef }) {
  const [orders, setOrders] = useState(initialOrders);
  const [tab, setTab] = useState("All");
  const [supplier, setSupplier] = useState("All Suppliers");
  const [creating, setCreating] = useState(false);
  const [selected, setSelected] = useState(null);
  const [receiving, setReceiving] = useState(null);
  const [toast, showToast] = useToast();

  const rows = orders.filter(
    (row) => (tab === "All" || tabStatus[tab].includes(row.status)) && (supplier === "All Suppliers" || row.supplier === supplier) && (branch === "All branches" || row.branch === branch),
  );
  const partial = orders.find((row) => row.id === "PO-4089");

  function receive(id, qty) {
    const order = orders.find((row) => row.id === id);
    setOrders((current) => current.map((row) => (row.id === id ? { ...row, status: qty >= row.ordered ? "Received" : "Partial", expected: "Today" } : row)));
    setReceiving(null);
    setSelected(null);
    showToast(`${id} receipt confirmed (${qty}/${order.ordered})`);
  }

  function exportCsv() {
    downloadCsv("purchase-orders.csv", [["PO #", "Supplier", "Branch", "PR Ref", "Value (SAR)", "Expected", "Status"], ...rows.map((row) => [row.id, row.supplier, branchFull(row.branch), row.pr, row.value, row.expected, row.status])]);
    showToast("Purchase orders exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs options={tabs} value={tab} onChange={setTab} label="Order status" />
        <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>
          New Purchase Order
        </Button>
      </div>
      <div ref={menusRef} className="-mt-2 flex flex-wrap items-center gap-3">
        <Filter id="supplier" value={supplier} options={supplierOptions} onChange={setSupplier} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Button icon="download" onClick={exportCsv} className="ml-auto">
          Export
        </Button>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Open Orders" value="11" icon="layers-01" note="4 suppliers · in transit" />
        <KpiCard label="Orders Value This Month" prefix="SAR" value="412,800" icon="file-dollar" note="▲ 6.2% vs last month" tone="up" />
        <KpiCard label="Overdue Deliveries" value="3" icon="alert-circle" note="Oldest overdue 2 days" tone="down" />
        <KpiCard label="On-Time Delivery" value="91%" icon="checkmark-circle-01" note="▲ 2.4% vs last month" tone="up" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[1.9fr_1fr]">
        <Card title="Purchase Orders">
          <Table head={["PO #", "Supplier", "Branch", "PR Ref", "Value", "Expected", "Status", "Action"]} minWidth={660}>
            {rows.map((row) => (
              <tr key={row.id} className={`${tr} cursor-pointer hover:bg-[#FAFAFA]`} onClick={() => setSelected(row.id)}>
                <td className={`${td} font-medium`}>{row.id}</td>
                <td className={td}>{row.supplier}</td>
                <td className={td}>{row.branch}</td>
                <td className={td}>{row.pr}</td>
                <td className={`${td} whitespace-nowrap`}>{sar(row.value)}</td>
                <td className={`${td} ${row.status === "Overdue" ? "text-danger" : ""}`}>{row.expected}</td>
                <td className={td}>
                  <Pill tone={statusTone[row.status]}>{row.status}</Pill>
                </td>
                <td className={td} onClick={(event) => event.stopPropagation()}>
                  {row.status === "Overdue" ? (
                    <button type="button" onClick={() => showToast(`Reminder sent to ${row.supplier}`)} className="text-[12px] font-medium text-danger hover:underline">
                      Remind
                    </button>
                  ) : row.status === "Received" ? (
                    <button type="button" onClick={() => setSelected(row.id)} className="text-[12px] font-medium text-secondary hover:underline">
                      View
                    </button>
                  ) : (
                    <button type="button" onClick={() => setReceiving(row.id)} className="text-[12px] font-medium text-secondary hover:underline">
                      Receive
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {!rows.length && (
              <tr>
                <td colSpan={8} className={`${td} py-8 text-center text-muted`}>
                  No purchase orders match your filters.
                </td>
              </tr>
            )}
          </Table>
        </Card>

        <Card title="Today's Deliveries">
          <ul className="flex flex-col gap-3">
            {[
              { id: "PO-4091", supplier: "Almarai Supply", where: "Riyadh 01 · 10:00 AM", tag: "Due", tone: "info" },
              { id: "PO-4089", supplier: "Gulf Bakery", where: "Riyadh 02 · 01:30 PM", tag: "Partial", tone: "warning" },
            ].map((row) => (
              <li key={row.id} className="flex items-center justify-between gap-3">
                <div>
                  <p className="text-[12px] font-medium leading-[1.5] text-ink">
                    {row.id} · {row.supplier}
                  </p>
                  <p className="text-[11px] leading-[1.5] text-muted">{row.where}</p>
                </div>
                <Pill tone={row.tone}>{row.tag}</Pill>
              </li>
            ))}
          </ul>
          <div className="mt-6 border-t border-line pt-5">
            <h3 className="mb-3 text-sm font-semibold leading-[1.5] text-ink">Receive Order · PO-4089</h3>
            <ReceiveForm key={partial.status} order={partial} compact onConfirm={(qty) => receive("PO-4089", qty)} />
          </div>
        </Card>
      </section>

      {creating && (
        <CreatePoModal
          onClose={() => setCreating(false)}
          onCreate={(data) => {
            const id = `PO-${4092 + orders.length - initialOrders.length}`;
            setOrders((current) => [{ id, ...data, expected: "In 1 day", status: "Sent", ordered: 200 }, ...current]);
            setCreating(false);
            showToast(`${id} created and sent to ${data.supplier}`);
          }}
        />
      )}
      {selected && (
        <PoDrawer
          order={orders.find((row) => row.id === selected)}
          onClose={() => setSelected(null)}
          onReceive={() => setReceiving(selected)}
          onRemind={() => showToast(`Reminder sent to ${orders.find((row) => row.id === selected).supplier}`)}
        />
      )}
      {receiving &&
        (() => {
          const order = orders.find((row) => row.id === receiving);
          return (
            <Modal title={`Receive Order — ${order.id}`} subtitle={`Supplier: ${order.supplier} · Branch: ${branchFull(order.branch)}`} onClose={() => setReceiving(null)} width={520} gap={18}>
              <ReceiveForm order={order} onConfirm={(qty) => receive(order.id, qty)} />
            </Modal>
          );
        })()}
      {toast}
    </div>
  );
}
