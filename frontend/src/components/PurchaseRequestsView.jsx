import { useState } from "react";
import { directory } from "./BranchesView";
import { Button, Card, Drawer, Field, Filter, Icon, KpiCard, Modal, Pill, SearchBox, Table, Tabs, branchFull, downloadCsv, inputClass, td as tdBase, tr, useToast } from "./kit";

const td = `${tdBase} whitespace-nowrap !px-2.5`;

// Mock purchase requests until the ERP purchasing module is connected.
const initialRequests = [
  { id: "PR-1042", branch: "Riyadh 01", by: "Fahad A.", items: 6, value: 14200, date: "Today", status: "Pending" },
  { id: "PR-1041", branch: "Jeddah 01", by: "Noura S.", items: 4, value: 9850, date: "Today", status: "Pending" },
  { id: "PR-1040", branch: "Riyadh 02", by: "Tariq M.", items: 8, value: 21400, date: "1d ago", status: "Approved" },
  { id: "PR-1039", branch: "Dammam 01", by: "Omar K.", items: 5, value: 11600, date: "2d ago", status: "Converted" },
  { id: "PR-1038", branch: "Riyadh 01", by: "Fahad A.", items: 3, value: 4150, date: "3d ago", status: "Rejected" },
];

const lines = [
  { item: "Wagyu Beef Patty", unit: "kg", qty: 60, price: 120 },
  { item: "Brioche Burger Bun", unit: "pcs", qty: 600, price: 4 },
  { item: "Cheddar Cheese", unit: "kg", qty: 40, price: 72 },
];

const suggestions = [
  { item: "Brioche Burger Bun", qty: 250, unit: "pcs", price: 4, note: "Out of stock", branch: "Riyadh 01" },
  { item: "Wagyu Beef Patty", qty: 40, unit: "kg", price: 120, note: "2.1d cover", branch: "Riyadh 01" },
  { item: "Truffle Oil", qty: 12, unit: "L", price: 85, note: "1.8d cover", branch: "Jeddah 01" },
  { item: "Fresh Romaine", qty: 20, unit: "kg", price: 14, note: "1.5d cover", branch: "Riyadh 02" },
];

const statusTone = { Pending: "warning", Approved: "success", Converted: "info", Rejected: "danger" };
const tabs = ["All", "Pending Approval", "Approved", "Rejected", "Converted to PO"];
const tabStatus = { "Pending Approval": "Pending", Approved: "Approved", Rejected: "Rejected", "Converted to PO": "Converted" };
const branchOptions = ["All branches", ...directory.map((item) => item.name)];
const sar = (value) => `SAR ${Math.round(value).toLocaleString("en-US")}`;

function NewRequestModal({ initial, onClose, onSubmit }) {
  const [branch, setBranch] = useState(initial[0]?.branch ?? "Riyadh 01");
  const [date, setDate] = useState("2026-12-08");
  const [items, setItems] = useState(
    initial.length
      ? initial
      : [
          { item: "Brioche Burger Bun", qty: 250, unit: "pcs", price: 4 },
          { item: "Wagyu Beef Patty", qty: 40, unit: "kg", price: 120 },
        ],
  );
  const [notes, setNotes] = useState("Urgent restock ahead of Thursday weekend peak.");
  const total = items.reduce((sum, row) => sum + row.qty * row.price, 0);
  const setQty = (index, qty) => setItems((current) => current.map((row, i) => (i === index ? { ...row, qty: Number(qty) || 0 } : row)));

  return (
    <Modal title="New Purchase Request" onClose={onClose} width={520} gap={18}>
      <form
        className="flex flex-col gap-[18px]"
        onSubmit={(event) => {
          event.preventDefault();
          onSubmit({ branch, items: items.length, value: total });
        }}
      >
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Branch">
            <select value={branch} onChange={(event) => setBranch(event.target.value)} className={inputClass}>
              {directory.map((item) => (
                <option key={item.name} value={item.name}>
                  {branchFull(item.name)}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Required By Date">
            <input type="date" value={date} onChange={(event) => setDate(event.target.value)} className={inputClass} />
          </Field>
        </div>
        <div className="flex flex-col gap-1.5">
          <span className="text-[12px] font-medium leading-[1.5] text-subtle">Items & Quantities</span>
          <ul className="flex flex-col">
            {items.map((row, index) => (
              <li key={row.item} className="grid h-[55px] grid-cols-[1fr_120px_90px_28px] items-center gap-3 border-b border-line/70 text-[12px] leading-[1.5]">
                <span className="font-medium text-ink">{row.item}</span>
                <label className="flex items-center gap-1.5 text-muted">
                  <input type="number" min="0" value={row.qty} onChange={(event) => setQty(index, event.target.value)} aria-label={`Quantity for ${row.item}`} className="h-8 w-16 rounded-lg border border-line px-2 text-ink outline-none focus:border-secondary" />
                  {row.unit}
                </label>
                <span className="text-right text-ink">{sar(row.qty * row.price)}</span>
                <button type="button" aria-label={`Remove ${row.item}`} onClick={() => setItems((current) => current.filter((_, i) => i !== index))} className="rounded-md p-1 text-muted hover:bg-[#F1F1F1]">
                  <Icon name="close" className="size-4" />
                </button>
              </li>
            ))}
          </ul>
          <p className="text-right text-[12px] font-medium text-ink">Est. Total: {sar(total)}</p>
        </div>
        <Field label="Notes">
          <textarea value={notes} onChange={(event) => setNotes(event.target.value)} rows={3} className={`${inputClass} !h-16 py-2.5 !text-[12px]`} />
        </Field>
        <Button type="submit" variant="primary" icon="plus" disabled={!items.length} className="w-full">
          Submit Request
        </Button>
      </form>
    </Modal>
  );
}

function RejectModal({ id, onClose, onConfirm }) {
  const [reason, setReason] = useState("");
  return (
    <Modal
      title={`Reject ${id}`}
      onClose={onClose}
      width={380}
      footer={
        <>
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="danger" className="!h-10" disabled={!reason.trim()} onClick={() => onConfirm(reason.trim())}>
            Confirm Reject
          </Button>
        </>
      }
    >
      {/* Figma: 16px between the label and the box here (not the usual 6px). */}
      <label className="flex flex-col gap-4">
        <span className="text-[12px] font-medium leading-[1.5] text-subtle">Rejection Reason (Required)</span>
        <textarea autoFocus value={reason} onChange={(event) => setReason(event.target.value)} rows={4} placeholder="Enter reason for rejecting this request..." className={`${inputClass} !h-[84px] py-2.5 !text-[12px]`} />
      </label>
    </Modal>
  );
}

function RequestDrawer({ request, onClose, onApprove, onReject }) {
  const total = lines.reduce((sum, row) => sum + row.qty * row.price, 0);
  const pending = request.status === "Pending";
  return (
    <Drawer
      title={request.id}
      onClose={onClose}
      width={560}
      header={
        <div className="flex items-center gap-3">
          <h2 className="text-base font-semibold leading-[1.5] text-ink">{request.id}</h2>
          <Pill tone={statusTone[request.status]}>{request.status === "Pending" ? "Pending Approval" : request.status}</Pill>
        </div>
      }
      footer={
        pending ? (
          <>
            <button type="button" onClick={onReject} className="inline-flex h-11 items-center rounded-xl border border-danger px-4 text-sm font-medium text-danger hover:bg-[#FDECEE]">
              Reject
            </button>
            <Button variant="primary" icon="check" onClick={onApprove}>
              Approve Request
            </Button>
          </>
        ) : null
      }
    >
      <div className="flex flex-col gap-5">
        <dl className="flex flex-col gap-2 rounded-xl bg-secondary-soft/50 p-4 text-[12px] leading-[1.5]">
          {[
            ["Branch", branchFull(request.branch)],
            ["Requested By", request.by === "Fahad A." ? "Khaled Al-Otaibi" : request.by],
            ["Date", "02/12/2026"],
            ["Est. Total", sar(total)],
          ].map(([label, value]) => (
            <div key={label} className="flex justify-between gap-4">
              <dt className="text-muted">{label}</dt>
              <dd className="font-medium text-ink">{value}</dd>
            </div>
          ))}
        </dl>
        <Table head={["Item", "Unit", "Req. Qty", "Unit Price", "Subtotal"]} minWidth={420}>
          {lines.map((row) => (
            <tr key={row.item} className={tr}>
              <td className={`${td} font-medium`}>{row.item}</td>
              <td className={td}>{row.unit}</td>
              <td className={td}>{row.qty}</td>
              <td className={td}>{sar(row.price)}</td>
              <td className={td}>{sar(row.qty * row.price)}</td>
            </tr>
          ))}
        </Table>
        {request.reason && <p className="rounded-xl bg-[#FDECEE] px-3 py-2 text-[12px] text-danger">Rejection reason: {request.reason}</p>}
      </div>
    </Drawer>
  );
}

export default function PurchaseRequestsView({ period, periods, branch, setPeriod, setBranch, openMenu, setOpenMenu, menusRef }) {
  const [requests, setRequests] = useState(initialRequests);
  const [tab, setTab] = useState("All");
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(null); // null | [] | [prefilled items]
  const [selected, setSelected] = useState(null);
  const [rejecting, setRejecting] = useState(null);
  const [toast, showToast] = useToast();

  const text = query.trim().toLowerCase();
  const rows = requests.filter(
    (row) => (tab === "All" || row.status === tabStatus[tab]) && (branch === "All branches" || row.branch === branch) && (!text || row.id.toLowerCase().includes(text)),
  );
  const setStatus = (id, status, extra = {}) => setRequests((current) => current.map((row) => (row.id === id ? { ...row, status, ...extra } : row)));

  function approve(id) {
    setStatus(id, "Approved");
    setSelected(null);
    showToast(`${id} approved`);
  }

  function exportCsv() {
    downloadCsv("purchase-requests.csv", [["PR #", "Branch", "Requested By", "Items", "Est. Value (SAR)", "Date", "Status"], ...rows.map((row) => [row.id, branchFull(row.branch), row.by, row.items, row.value, row.date, row.status])]);
    showToast("Purchase requests exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs options={tabs} value={tab} onChange={setTab} label="Request status" />
        <div className="flex gap-3">
          <Button variant="primary" icon="plus" onClick={() => setCreating([])}>
            New Request
          </Button>
          <Button icon="download" onClick={exportCsv}>
            Export
          </Button>
        </div>
      </div>
      <div ref={menusRef} className="-mt-2 flex flex-wrap items-center gap-3">
        <Filter id="branch" value={branch} options={branchOptions} onChange={setBranch} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="period" value={period} options={periods} onChange={setPeriod} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <SearchBox value={query} onChange={setQuery} placeholder="PR Number..." className="w-full sm:w-[200px]" />
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Open Requests" value="14" icon="layers-01" note="4 branches active" />
        <KpiCard label="Pending My Approval" value={String(requests.filter((row) => row.status === "Pending").length + 3)} icon="alert-circle" note="Oldest: 2 days" tone="down" />
        <KpiCard label="Open Requests Value" prefix="SAR" value="86,400" icon="file-dollar" note="Estimated total" />
        <KpiCard label="Avg Approval Time" value="7.5 hrs" icon="loader-circle" note="▼ 2 hrs vs last month" tone="up" />
      </section>

      <section className="grid grid-cols-1 gap-6 xl:grid-cols-[2.2fr_1fr]">
        <Card title="Purchase Requests">
          <Table head={["PR #", "Branch", "Requested By", "Items", "Est. Value", "Date", "Status", "Action"]} minWidth={660}>
            {rows.map((row) => (
              <tr key={row.id} className={`${tr} cursor-pointer hover:bg-[#FAFAFA]`} onClick={() => setSelected(row)}>
                <td className={`${td} font-medium`}>{row.id}</td>
                <td className={td}>{row.branch}</td>
                <td className={td}>{row.by}</td>
                <td className={td}>{row.items}</td>
                <td className={`${td} whitespace-nowrap`}>{sar(row.value)}</td>
                <td className={td}>{row.date}</td>
                <td className={td}>
                  <Pill tone={statusTone[row.status]}>{row.status}</Pill>
                </td>
                <td className={td} onClick={(event) => event.stopPropagation()}>
                  {row.status === "Pending" ? (
                    <span className="inline-flex items-center gap-1.5">
                      <button type="button" onClick={() => approve(row.id)} className="rounded-full bg-success-soft px-2.5 py-0.5 text-[12px] font-medium text-success hover:opacity-80">
                        ✓ Approve
                      </button>
                      <button type="button" aria-label={`Reject ${row.id}`} onClick={() => setRejecting(row.id)} className="rounded-full bg-[#FDECEE] px-2 py-0.5 text-[12px] font-medium text-danger hover:opacity-80">
                        ×
                      </button>
                    </span>
                  ) : row.status === "Approved" ? (
                    <button
                      type="button"
                      onClick={() => {
                        setStatus(row.id, "Converted");
                        showToast(`${row.id} converted to a purchase order`);
                      }}
                      className="rounded-full bg-secondary-soft px-2.5 py-0.5 text-[12px] font-medium text-primary hover:opacity-80"
                    >
                      Convert to PO
                    </button>
                  ) : (
                    <button type="button" onClick={() => setSelected(row)} className="text-[12px] font-medium text-secondary hover:underline">
                      View
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {!rows.length && (
              <tr>
                <td colSpan={8} className={`${td} py-8 text-center text-muted`}>
                  No purchase requests match your filters.
                </td>
              </tr>
            )}
          </Table>
        </Card>

        <Card title="Inventory Auto-Suggestions" subtitle="Items below minimum stock or < 2 days cover">
          <ul className="flex flex-col gap-3">
            {suggestions.map((row) => (
              <li key={row.item} className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2.5">
                <div>
                  <p className="text-[12px] font-medium leading-[1.5] text-ink">
                    {row.item} ({row.qty} {row.unit})
                  </p>
                  <p className="text-[11px] leading-[1.5] text-danger">
                    {row.note} · {row.branch}
                  </p>
                </div>
                <Button className="h-8 px-3 text-[12px]" icon="plus" onClick={() => setCreating([{ ...row }])}>
                  Add
                </Button>
              </li>
            ))}
          </ul>
        </Card>
      </section>

      {creating && (
        <NewRequestModal
          initial={creating}
          onClose={() => setCreating(null)}
          onSubmit={({ branch: name, items, value }) => {
            const id = `PR-${1043 + requests.length - initialRequests.length}`;
            setRequests((current) => [{ id, branch: name, by: "You", items, value, date: "Today", status: "Pending" }, ...current]);
            setCreating(null);
            showToast(`${id} submitted for approval`);
          }}
        />
      )}
      {selected && (
        <RequestDrawer
          request={requests.find((row) => row.id === selected.id) ?? selected}
          onClose={() => setSelected(null)}
          onApprove={() => approve(selected.id)}
          onReject={() => setRejecting(selected.id)}
        />
      )}
      {rejecting && (
        <RejectModal
          id={rejecting}
          onClose={() => setRejecting(null)}
          onConfirm={(reason) => {
            setStatus(rejecting, "Rejected", { reason });
            showToast(`${rejecting} rejected`);
            setRejecting(null);
            setSelected(null);
          }}
        />
      )}
      {toast}
    </div>
  );
}
