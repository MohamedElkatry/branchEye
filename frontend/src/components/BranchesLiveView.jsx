import { useEffect, useState } from "react";
import { createBranch, messageOf, updateBranch } from "../auth/api";
import { hoursOf, shortTime, useBranches } from "../branches";
import { directory } from "./BranchesView";
import { Banner, Button, Card, Field, Filter, InfoRows, KpiCard, Modal, Pill, SearchBox, Table, downloadCsv, inputClass, money, td as tdBase, tr, useToast } from "./kit";

// The company's branches, from the API (backend/README.md, "Branches and products"), laid out as in
// the Figma "Branches Directory" frame. BranchesView is the mock page of the GitHub Pages demo.

// The API doesn't have these yet, so each branch borrows them from a mock one, as on the other pages.
// A closed branch has no sync or sales.
function withMock(branch) {
  const { district, manager, pos, erp, staff, lastSync, today, status } = directory.find((item) => item.name === branch.mockName);
  return { ...branch, district, manager, pos, erp, staff, ...(branch.isActive && { lastSync, today, syncIssue: status !== "Open" }) };
}

// Mock places on the map, as [left %, top %].
const mapSpots = [[22, 58], [50, 42], [55, 62], [80, 40], [22, 20], [50, 20], [80, 18], [84, 62], [22, 38], [22, 82], [50, 84], [80, 84]];

const td = `${tdBase.replace("px-3", "px-1")} whitespace-nowrap`; // the padding of a compact Table
const statusOptions = ["All Statuses", "Active", "Closed", "Sync Issue"];
const allCities = "All Cities";

const statusOf = (branch) => (branch.isActive ? "Active" : "Closed");
// Dates come without a time, which JavaScript reads as midnight UTC.
const formatDate = (value) => (value ? new Date(value).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" }) : "—");

// Every field the API replaces on save.
const toForm = (branch) => ({
  name: branch?.name ?? "",
  code: branch?.code ?? "",
  city: branch?.city ?? "",
  street: branch?.street ?? "",
  phone: branch?.phone ?? "",
  opensAt: shortTime(branch?.opensAt),
  closesAt: shortTime(branch?.closesAt),
  businessDayCutoff: shortTime(branch?.businessDayCutoff) || "05:00",
  openedOn: branch?.openedOn ?? "",
  comparableFrom: branch?.comparableFrom ?? "",
  isActive: branch?.isActive ?? true,
});

// The API rejects "" for a time or a date.
const toBody = (form) => Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value === "" ? null : value]));

// branch: the one to edit, or null to add a new one.
function BranchModal({ branch, onClose, onSaved }) {
  const [form, setForm] = useState(() => toForm(branch));
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));

  const code = form.code.trim();
  const codeOk = /^[A-Za-z0-9_-]*$/.test(code);
  const valid = form.name.trim() && code && codeOk;

  // The rules for hours and dates are the API's; its message says what to fix.
  async function save(event) {
    event.preventDefault();
    if (!valid || busy) return;
    setFailure("");
    setBusy(true);
    try {
      const body = toBody(form);
      onSaved(await (branch ? updateBranch(branch.id, body) : createBranch(body)));
    } catch (error) {
      setFailure(messageOf(error));
      setBusy(false);
    }
  }

  return (
    <Modal title={branch ? "Edit Branch" : "Add Branch"} onClose={onClose} width={560}>
      <form className="flex flex-col gap-4" onSubmit={save}>
        <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2">
          <Field label="Branch Name">
            <input autoFocus value={form.name} onChange={set("name")} maxLength={100} placeholder="Riyadh 01" className={inputClass} />
          </Field>
          <Field label="Branch Code" hint={codeOk ? undefined : "Use only letters, digits, - or _"}>
            <input value={form.code} onChange={set("code")} maxLength={20} placeholder="RYD01" className={`${inputClass} uppercase placeholder:normal-case`} />
          </Field>
          <Field label="City (optional)">
            <input value={form.city} onChange={set("city")} maxLength={200} className={inputClass} />
          </Field>
          <Field label="Phone (optional)">
            <input type="tel" value={form.phone} onChange={set("phone")} maxLength={30} className={inputClass} />
          </Field>
        </div>
        <Field label="Street (optional)">
          <input value={form.street} onChange={set("street")} maxLength={200} className={inputClass} />
        </Field>
        <div>
          <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-3">
            <Field label="Opens At">
              <input type="time" value={form.opensAt} onChange={set("opensAt")} className={inputClass} />
            </Field>
            <Field label="Closes At">
              <input type="time" value={form.closesAt} onChange={set("closesAt")} className={inputClass} />
            </Field>
            <Field label="Business Day Starts">
              <input type="time" value={form.businessDayCutoff} onChange={set("businessDayCutoff")} className={inputClass} />
            </Field>
          </div>
          <p className="mt-1.5 text-[11px] leading-[1.5] text-muted">Leave the opening and closing times empty for a branch open 24 hours. Orders before the business day starts count for the day before.</p>
        </div>
        <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2">
          <Field label="Opened On (optional)">
            <input type="date" value={form.openedOn} onChange={set("openedOn")} className={inputClass} />
          </Field>
          <Field label="Compare From (optional)" hint="First day it counts in like-for-like comparisons">
            <input type="date" value={form.comparableFrom} onChange={set("comparableFrom")} className={inputClass} />
          </Field>
        </div>
        {branch && (
          <Field label="Status" hint="A closed branch keeps its past figures.">
            <select value={statusOf(form)} onChange={(event) => setForm((current) => ({ ...current, isActive: event.target.value === "Active" }))} className={inputClass}>
              <option>Active</option>
              <option>Closed</option>
            </select>
          </Field>
        )}
        {failure && (
          <p role="alert" className="text-[12px] font-medium leading-[1.5] text-danger">
            {failure}
          </p>
        )}
        <div className="flex justify-end gap-3">
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" className="!h-10" disabled={!valid || busy}>
            {branch ? "Save Changes" : "Add Branch"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export default function BranchesLiveView({ canManage, openMenu, setOpenMenu, menusRef, onOpenPerformance }) {
  const { branches: companyBranches, refresh, saveBranch } = useBranches();
  const [query, setQuery] = useState("");
  const [city, setCity] = useState(allCities);
  const [status, setStatus] = useState(statusOptions[0]);
  const [selectedId, setSelectedId] = useState(null);
  const [dialog, setDialog] = useState(null); // { branch }, with null for a new one
  const [toast, showToast] = useToast();

  useEffect(refresh, [refresh]);

  function saved(branch) {
    const isNew = !dialog.branch;
    saveBranch(branch);
    setSelectedId(branch.id);
    setDialog(null);
    showToast(`${branch.name} ${isNew ? "added" : "updated"}`);
  }

  const branches = companyBranches.map(withMock);
  const cities = [...new Set(branches.map((item) => item.city).filter(Boolean))].sort();
  // Editing the last branch of a city can leave the filter on a city that is gone.
  const activeCity = cities.includes(city) ? city : allCities;
  const text = query.trim().toLowerCase();
  const rows = branches.filter(
    (item) =>
      (activeCity === allCities || item.city === activeCity) &&
      (status === statusOptions[0] || statusOf(item) === status || (status === "Sync Issue" && item.syncIssue)) &&
      (!text || `${item.name} ${item.code} ${item.city ?? ""} ${item.street ?? ""} ${item.manager}`.toLowerCase().includes(text)),
  );
  const selected = branches.find((item) => item.id === selectedId) ?? branches[0];
  const active = branches.filter((item) => item.isActive);
  const closedCount = branches.length - active.length;
  const issues = active.filter((item) => item.syncIssue);
  const onMap = [...branches].sort((a, b) => a.id - b.id).map((item, index) => ({ item, spot: mapSpots[index % mapSpots.length] })).filter(({ item }) => item.isActive);
  const rowLink = "font-medium text-secondary hover:underline";

  function exportCsv() {
    downloadCsv("branches.csv", [
      ["Code", "Branch", "City", "Street", "Phone", "Manager", "Hours", "Opened", "Status", "Last Sync", "Today's Sales"],
      ...rows.map((item) => [item.code, item.name, item.city ?? "", item.street ?? "", item.phone ?? "", item.manager, item.opensAt ? hoursOf(item) : "", item.openedOn ?? "", statusOf(item), item.lastSync ?? "", item.today ?? ""]),
    ]);
    showToast("Branches list exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      {branches.length === 0 ? (
        <Card>
          <div className="flex flex-col items-center gap-4 py-10 text-center">
            <div>
              <h2 className="text-sm font-semibold leading-[1.5] text-ink">No branches yet</h2>
              <p className="text-[12px] leading-[1.5] text-muted">{canManage ? "Add your first branch to get started." : "Branches you have access to will show here."}</p>
            </div>
            {canManage && (
              <Button variant="primary" icon="plus" onClick={() => setDialog({ branch: null })}>
                Add Branch
              </Button>
            )}
          </div>
        </Card>
      ) : (
        <>
          <div ref={menusRef} className="flex flex-wrap items-center gap-3">
            <SearchBox value={query} onChange={setQuery} placeholder="Search by branch or manager..." className="w-full sm:w-[260px]" />
            <Filter id="city" value={activeCity} options={[allCities, ...cities]} onChange={setCity} openMenu={openMenu} setOpenMenu={setOpenMenu} />
            <Filter id="status" value={status} options={statusOptions} onChange={setStatus} openMenu={openMenu} setOpenMenu={setOpenMenu} />
            <div className="ml-auto flex gap-3">
              {canManage && (
                <Button variant="primary" icon="plus" onClick={() => setDialog({ branch: null })}>
                  Add Branch
                </Button>
              )}
              <Button icon="download" onClick={exportCsv}>
                Export
              </Button>
            </div>
          </div>

          <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
            <KpiCard label="Total Branches" value={branches.length} icon="home-03" note={`${cities.length ? `${cities.length} ${cities.length === 1 ? "city" : "cities"} · ` : ""}${closedCount ? `${closedCount} closed` : "all active"}`} />
            <KpiCard label="Open Now" value={active.length - issues.length} icon="checkmark-circle-01" note="Per working hours" tone="up" />
            <KpiCard label="Sync Issues" value={issues.length} icon="alert-circle" note={issues.length ? `Last sync ${issues[0].lastSync.replace("h ago", " hours ago")}` : "All branches synced"} tone={issues.length ? "down" : "up"} />
            <KpiCard label="Today's Sales" prefix="SAR" value={money(active.reduce((sum, item) => sum + item.today, 0))} icon="file-dollar" note="▲ 5.1% vs same day last week" tone="up" />
          </section>

          <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[2.6fr_1fr]">
            <Card title="Branches List">
              <Table head={["Branch", "City", "Manager", "Hours", "Status", "Last Sync", "Today's Sales", "Actions"]} minWidth={0} compact>
                {rows.map((item) => (
                  <tr key={item.id} className={`${tr} ${item.id === selected.id ? "bg-secondary-soft/50" : ""}`}>
                    <td className={td}>
                      <p className="font-medium">{item.name}</p>
                      <p className="text-muted">{item.code}</p>
                    </td>
                    <td className={td}>{item.city ?? "—"}</td>
                    <td className={td}>{item.manager}</td>
                    <td className={td}>{hoursOf(item)}</td>
                    <td className={td}>
                      <Pill tone={item.isActive ? "success" : "neutral"}>{statusOf(item)}</Pill>
                    </td>
                    <td className={`${td} ${item.syncIssue ? "font-medium text-danger" : ""}`}>{item.lastSync ?? "—"}</td>
                    <td className={td}>{item.isActive ? `SAR ${money(item.today)}` : "—"}</td>
                    <td className={td}>
                      <div className="flex gap-3">
                        <button type="button" className={rowLink} onClick={() => setSelectedId(item.id)}>
                          View
                        </button>
                        {canManage && (
                          <button type="button" className={rowLink} onClick={() => setDialog({ branch: item })}>
                            Edit
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={8} className="py-8 text-center text-[12px] text-muted">
                      No branches match your filters.
                    </td>
                  </tr>
                )}
              </Table>
            </Card>

            <Card title="Selected Branch Details">
              <div className="flex flex-col gap-4">
                <h3 className="text-base font-semibold leading-[1.5] text-ink">{selected.name}</h3>
                <Button variant="primary" icon="plus" onClick={() => onOpenPerformance(selected.label)}>
                  Open Branch Performance
                </Button>
                <InfoRows
                  rows={[
                    ["Code", selected.code],
                    ["Address", [selected.street, selected.city].filter(Boolean).join(", ") || "—"],
                    ["District", selected.district],
                    ["Phone", selected.phone ?? "—"],
                    ["POS", selected.pos],
                    ["ERP Code", selected.erp],
                    ["Opened", formatDate(selected.openedOn)],
                    ["Staff", selected.staff],
                    ["Business Day Starts", shortTime(selected.businessDayCutoff)],
                    ["Compare From", formatDate(selected.comparableFrom)],
                  ]}
                />
                {selected.syncIssue && <Banner>No POS sales received for 3 hours</Banner>}
              </div>
            </Card>
          </section>

          <Card title="Branches Map" action={<span className="text-[12px] text-muted">{`Saudi Arabia · ${active.length} Active ${active.length === 1 ? "Location" : "Locations"}`}</span>}>
            <div className="relative h-[260px] overflow-hidden rounded-xl bg-[#EEF2F5]">
              <div className="absolute inset-0 grid grid-cols-3 grid-rows-2">
                {Array.from({ length: 6 }, (_, index) => (
                  <span key={index} className="border border-white/70" />
                ))}
              </div>
              {onMap.map(({ item, spot: [left, top] }) => (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setSelectedId(item.id)}
                  className={`absolute inline-flex max-w-[28%] -translate-x-1/2 -translate-y-1/2 items-center gap-1.5 rounded-full border bg-white px-3 py-1 text-[11px] font-medium leading-[1.5] text-ink ${item.syncIssue ? "border-danger" : "border-success"} ${item.id === selected.id ? "ring-2 ring-secondary/40" : ""}`}
                  style={{ left: `${left}%`, top: `${top}%` }}
                >
                  <span className={`size-2 shrink-0 rounded-full ${item.syncIssue ? "bg-danger" : "bg-success"}`} />
                  <span className="truncate">{item.label}</span>
                </button>
              ))}
            </div>
          </Card>
        </>
      )}

      {dialog && <BranchModal branch={dialog.branch} onClose={() => setDialog(null)} onSaved={saved} />}
      {toast}
    </div>
  );
}
