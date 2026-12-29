import { useState } from "react";
import { createListItem, getList, messageOf, updateListItem } from "../auth/api";
import { Button, Card, Field, Modal, Pill, inputClass, useToast } from "./kit";
import { LoadingCard, useLoaded, withItem } from "./loaded";

// The lists a company keeps for itself (backend/README.md, "Settings"). Not in Figma yet.
// Entries are turned off, never deleted, because past records refer to them.

export const statusOf = (item) => (item.isActive ? "Active" : "Turned Off");

// The status field of the edit dialogs.
export function StatusField({ isActive, onChange }) {
  return (
    <Field label="Status" hint="What is turned off keeps its past figures, but isn't offered for new records.">
      <select value={isActive ? "on" : "off"} onChange={(event) => onChange(event.target.value === "on")} className={inputClass}>
        <option value="on">Active</option>
        <option value="off">Turned Off</option>
      </select>
    </Field>
  );
}

// item: the entry to edit, or null to add a new one.
function ItemModal({ list, entry, item, onClose, onSaved }) {
  const [name, setName] = useState(item?.name ?? "");
  const [isActive, setIsActive] = useState(item?.isActive ?? true);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");

  async function save(event) {
    event.preventDefault();
    if (!name.trim() || busy) return;
    setFailure("");
    setBusy(true);
    try {
      onSaved(await (item ? updateListItem(list, item.id, { name, isActive }) : createListItem(list, name)));
    } catch (error) {
      setFailure(messageOf(error));
      setBusy(false);
    }
  }

  return (
    <Modal title={`${item ? "Edit" : "Add"} ${entry}`} onClose={onClose} width={420}>
      <form className="flex flex-col gap-4" onSubmit={save}>
        <Field label="Name">
          <input autoFocus value={name} onChange={(event) => setName(event.target.value)} maxLength={100} className={inputClass} />
        </Field>
        {item && <StatusField isActive={isActive} onChange={setIsActive} />}
        {failure && (
          <p role="alert" className="text-[12px] font-medium leading-[1.5] text-danger">
            {failure}
          </p>
        )}
        <div className="flex justify-end gap-3">
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" className="!h-10" disabled={!name.trim() || busy}>
            {item ? "Save Changes" : `Add ${entry}`}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

// One list. list: its path in the API. entry: what one of its entries is called, such as "Cost Center".
// onSaved gets the entry as saved, and whether it is new.
export function ListCard({ list, title, subtitle, entry, items, onSaved }) {
  const [dialog, setDialog] = useState(null); // { item }, with null for a new one

  return (
    <Card
      title={title}
      subtitle={subtitle}
      action={
        <Button variant="primary" icon="plus" className="!h-10" onClick={() => setDialog({ item: null })}>
          Add {entry}
        </Button>
      }
    >
      {items.length ? (
        <ul className="flex flex-col divide-y divide-line/70">
          {items.map((item) => (
            <li key={item.id} className="flex items-center gap-3 py-2 text-[12px] leading-[1.5]">
              <span className={`min-w-0 flex-1 break-words font-medium ${item.isActive ? "text-ink" : "text-muted"}`}>{item.name}</span>
              <Pill tone={item.isActive ? "success" : "neutral"}>{statusOf(item)}</Pill>
              <Button variant="ghost" className="!h-8 px-3 text-[12px]" onClick={() => setDialog({ item })}>
                Edit
              </Button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="py-6 text-center text-[12px] text-muted">Nothing here yet.</p>
      )}
      {dialog && (
        <ItemModal
          list={list}
          entry={entry}
          item={dialog.item}
          onClose={() => setDialog(null)}
          onSaved={(item) => {
            setDialog(null);
            onSaved(item, !dialog.item);
          }}
        />
      )}
    </Card>
  );
}

const lists = [
  { list: "sales-channels", title: "Sales Channels", subtitle: "Where orders come from", entry: "Channel" },
  { list: "payment-methods", title: "Payment Methods", subtitle: "How customers pay", entry: "Method" },
  { list: "cost-centers", title: "Cost Centers", subtitle: "What expenses are grouped by", entry: "Cost Center" },
  { list: "waste-reasons", title: "Waste Reasons", subtitle: "Offered when waste is logged", entry: "Reason" },
];

const loadLists = () => Promise.all(lists.map(({ list }) => getList(list))).then((loaded) => Object.fromEntries(lists.map(({ list }, index) => [list, loaded[index]])));

// The Lists tab of the Settings page. Product categories are on the Products page.
export default function CompanyLists() {
  const { data, setData, failure, reload } = useLoaded(loadLists);
  const [toast, showToast] = useToast();

  if (!data) return <LoadingCard what="lists" failure={failure} onRetry={reload} />;

  return (
    <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-2">
      {lists.map((item) => (
        <ListCard
          key={item.list}
          {...item}
          items={data[item.list]}
          onSaved={(saved, isNew) => {
            setData((current) => ({ ...current, [item.list]: withItem(current[item.list], saved) }));
            showToast(`${saved.name} ${isNew ? "added" : "updated"}`);
          }}
        />
      ))}
      {toast}
    </section>
  );
}
