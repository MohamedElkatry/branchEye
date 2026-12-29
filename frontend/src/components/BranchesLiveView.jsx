import { useCallback, useEffect, useState } from "react";
import { createBranch, getBranches, messageOf, updateBranch } from "../auth/api";
import { Button, Card, Field, Filter, InfoRows, KpiCard, Modal, Pill, SearchBox, Table, downloadCsv, inputClass, td as tdBase, tr, useToast } from "./kit";

// The company's branches, from the API (backend/README.md, "Branches and products").
// The Figma "Branches Directory" frame also shows each branch's manager, sync status, sales and
// place on the map. The API has none of those yet, so they are left out here and only
// BranchesView, the mock page of the GitHub Pages demo, still shows them.

const td = `${tdBase} whitespace-nowrap`;
const statusOptions = ["All Statuses", "Active", "Closed"];
const allCities = "All Cities";

const statusOf = (branch) => (branch.isActive ? "Active" : "Closed");
const shortTime = (value) => value?.slice(0, 5) ?? ""; // the API sends HH:mm:ss
const hoursOf = (branch) => (branch.opensAt ? `${shortTime(branch.opensAt)} – ${shortTime(branch.closesAt)}` : "—");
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

export default function BranchesLiveView({ canManage, openMenu, setOpenMenu, menusRef }) {
  const [branches, setBranches] = useState(null); // null until loaded
  const [failure, setFailure] = useState("");
  const [query, setQuery] = useState("");
  const [city, setCity] = useState(allCities);
  const [status, setStatus] = useState(statusOptions[0]);
  const [selectedId, setSelectedId] = useState(null);
  const [dialog, setDialog] = useState(null); // { branch }, with null for a new one
  const [toast, showToast] = useToast();

  const load = useCallback(() => {
    setFailure("");
    getBranches().then(setBranches, (error) => setFailure(messageOf(error)));
  }, []);

  useEffect(load, [load]);

  function saved(branch) {
    const isNew = !dialog.branch;
    setBranches((current) => [...current.filter((item) => item.id !== branch.id), branch].sort((a, b) => a.name.localeCompare(b.name)));
    setSelectedId(branch.id);
    setDialog(null);
    showToast(`${branch.name} ${isNew ? "added" : "updated"}`);
  }

  if (!branches) {
    return (
      <Card>
        {failure ? (
          <div role="alert" className="flex flex-col items-center gap-4 py-10 text-center text-sm text-subtle">
            <p>{failure}</p>
            <Button onClick={load}>Try Again</Button>
          </div>
        ) : (
          <p role="status" className="py-10 text-center text-sm text-muted">
            Loading branches...
          </p>
        )}
      </Card>
    );
  }

  const cities = [...new Set(branches.map((item) => item.city).filter(Boolean))].sort();
  // Editing the last branch of a city can leave the filter on a city that is gone.
  const activeCity = cities.includes(city) ? city : allCities;
  const text = query.trim().toLowerCase();
  const rows = branches.filter(
    (item) => (activeCity === allCities || item.city === activeCity) && (status === statusOptions[0] || statusOf(item) === status) && (!text || `${item.name} ${item.code} ${item.city ?? ""} ${item.street ?? ""}`.toLowerCase().includes(text)),
  );
  const selected = branches.find((item) => item.id === selectedId) ?? branches[0];
  const activeCount = branches.filter((item) => item.isActive).length;
  const rowButton = "!h-8 px-3 text-[12px]";

  function exportCsv() {
    downloadCsv("branches.csv", [
      ["Code", "Branch", "City", "Street", "Phone", "Hours", "Opened", "Status"],
      ...rows.map((item) => [item.code, item.name, item.city ?? "", item.street ?? "", item.phone ?? "", item.opensAt ? hoursOf(item) : "", item.openedOn ?? "", statusOf(item)]),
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
            <SearchBox value={query} onChange={setQuery} placeholder="Search by name, code or city..." className="w-full sm:w-[260px]" />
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

          <section className="grid grid-cols-1 gap-6 sm:grid-cols-3">
            <KpiCard label="Total Branches" value={branches.length} icon="home-03" note={cities.length ? `${cities.length} ${cities.length === 1 ? "city" : "cities"}` : "No cities entered yet"} />
            <KpiCard label="Active" value={activeCount} icon="checkmark-circle-01" note="Used in new records" />
            <KpiCard label="Closed" value={branches.length - activeCount} icon="alert-circle" note="Kept for past figures" />
          </section>

          <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[2.6fr_1fr]">
            <Card title="Branches List">
              <Table head={["Branch", "City", "Hours", "Opened", "Status", "Actions"]} minWidth={640}>
                {rows.map((item) => (
                  <tr key={item.id} className={`${tr} ${item.id === selected.id ? "bg-secondary-soft/50" : ""}`}>
                    <td className={td}>
                      <p className="font-medium">{item.name}</p>
                      <p className="text-muted">{item.code}</p>
                    </td>
                    <td className={td}>{item.city ?? "—"}</td>
                    <td className={td}>{hoursOf(item)}</td>
                    <td className={td}>{formatDate(item.openedOn)}</td>
                    <td className={td}>
                      <Pill tone={item.isActive ? "success" : "neutral"}>{statusOf(item)}</Pill>
                    </td>
                    <td className={td}>
                      <div className="flex gap-2">
                        <Button variant="ghost" className={rowButton} onClick={() => setSelectedId(item.id)}>
                          View
                        </Button>
                        {canManage && (
                          <Button variant="ghost" className={rowButton} onClick={() => setDialog({ branch: item })}>
                            Edit
                          </Button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
                {rows.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-[12px] text-muted">
                      No branches match your filters.
                    </td>
                  </tr>
                )}
              </Table>
            </Card>

            <Card title="Selected Branch Details">
              <h3 className="mb-4 text-base font-semibold leading-[1.5] text-ink">{selected.name}</h3>
              <InfoRows
                rows={[
                  ["Code", selected.code],
                  ["Address", [selected.street, selected.city].filter(Boolean).join(", ") || "—"],
                  ["Phone", selected.phone ?? "—"],
                  ["Hours", hoursOf(selected)],
                  ["Business Day Starts", shortTime(selected.businessDayCutoff)],
                  ["Opened", formatDate(selected.openedOn)],
                  ["Compare From", formatDate(selected.comparableFrom)],
                ]}
              />
            </Card>
          </section>
        </>
      )}

      {dialog && <BranchModal branch={dialog.branch} onClose={() => setDialog(null)} onSaved={saved} />}
      {toast}
    </div>
  );
}
