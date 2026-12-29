import { useCallback, useEffect, useState } from "react";
import * as api from "../auth/api";
import { messageOf } from "../auth/api";
import { useBranches } from "../branches";
import { Banner, Button, Card, Field, Filter, Modal, Pill, SearchBox, Table, inputClass, td as tdBase, tr, useToast } from "./kit";

// The company's users, from the API (backend/README.md, "Users"). Not in Figma yet.

const td = `${tdBase} whitespace-nowrap`;

const statuses = {
  active: { label: "Active", tone: "success" },
  invited: { label: "Invited", tone: "warning" },
  deactivated: { label: "Deactivated", tone: "neutral" },
};
const statusOptions = ["All Statuses", ...Object.values(statuses).map((item) => item.label)];

const formatDate = (value) => (value ? new Date(value).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "—");
const branchCount = (count) => `${count} ${count === 1 ? "branch" : "branches"}`;

// user: the one to edit, or null to invite someone new.
function UserModal({ user, isSelf, roles, onClose, onSaved }) {
  const [form, setForm] = useState({ fullName: user?.fullName ?? "", email: user?.email ?? "", jobTitle: user?.jobTitle ?? "", roleId: user?.role.id ?? "" });
  const { branches } = useBranches();
  const [allBranches, setAllBranches] = useState(user?.allBranches ?? true);
  const [branchIds, setBranchIds] = useState(user?.branchIds ?? []);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));

  const role = roles.find((item) => item.id === form.roleId);
  const everyBranch = Boolean(role?.isAdmin) || allBranches;
  // Closed branches can't be picked, but the ones the user already has stay in the list: saving replaces them all.
  const choices = branches.filter((item) => item.isActive || user?.branchIds.includes(item.id));
  const toggleBranch = (id) => setBranchIds((current) => (current.includes(id) ? current.filter((item) => item !== id) : [...current, id]));
  const valid = form.fullName.trim() && role && (everyBranch || branchIds.length > 0) && (user || /^[^\s@]+@[^\s@]+$/.test(form.email.trim()));

  async function save(event) {
    event.preventDefault();
    if (!valid || busy) return;
    setFailure("");
    setBusy(true);
    const body = { fullName: form.fullName.trim(), jobTitle: form.jobTitle.trim(), roleId: form.roleId, allBranches: everyBranch, branchIds: everyBranch ? [] : branchIds };
    try {
      onSaved(await (user ? api.updateUser(user.id, body) : api.inviteUser({ ...body, email: form.email.trim() })));
    } catch (error) {
      setFailure(messageOf(error));
      setBusy(false);
    }
  }

  return (
    <Modal title={user ? "Edit User" : "Invite User"} subtitle={user ? undefined : "They get an email with a link to choose their password."} onClose={onClose} width={480}>
      <form className="flex flex-col gap-4" onSubmit={save}>
        <Field label="Full Name">
          <input autoFocus value={form.fullName} onChange={set("fullName")} className={inputClass} />
        </Field>
        <Field label="Email" hint={user ? "The email can't be changed." : undefined}>
          <input type="email" value={form.email} onChange={set("email")} readOnly={Boolean(user)} placeholder="name@company.com" className={`${inputClass} ${user ? "bg-[#F6F6F6] text-muted" : ""}`} />
        </Field>
        <Field label="Job Title (optional)">
          <input value={form.jobTitle} onChange={set("jobTitle")} className={inputClass} />
        </Field>
        <Field label="Role" hint={isSelf ? "You can't change your own role." : undefined}>
          <select value={form.roleId} onChange={set("roleId")} disabled={isSelf} className={`${inputClass} disabled:bg-[#F6F6F6] disabled:text-muted`}>
            <option value="" disabled>
              Choose a role
            </option>
            {roles.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </Field>
        {role && (
          <Field label="Branches" hint={role.isAdmin ? "Admins always see every branch." : choices.length ? undefined : "Add a branch first to choose specific ones."}>
            <select value={everyBranch ? "all" : "some"} onChange={(event) => setAllBranches(event.target.value === "all")} disabled={role.isAdmin || !choices.length} className={`${inputClass} disabled:bg-[#F6F6F6] disabled:text-muted`}>
              <option value="all">All branches</option>
              <option value="some">Specific branches</option>
            </select>
          </Field>
        )}
        {role && !everyBranch && (
          <fieldset className="flex max-h-[180px] flex-col gap-2.5 overflow-y-auto rounded-xl border border-line p-3">
            <legend className="px-1 text-[12px] font-medium leading-[1.5] text-subtle">{branchIds.length ? `${branchCount(branchIds.length)} chosen` : "Choose at least one branch"}</legend>
            {choices.map((item) => (
              <label key={item.id} className="flex cursor-pointer items-center gap-2 text-[12px] leading-[1.5] text-ink">
                <input type="checkbox" checked={branchIds.includes(item.id)} onChange={() => toggleBranch(item.id)} className="size-4 accent-primary" />
                {item.label}
                {!item.isActive && <span className="text-muted">(closed)</span>}
              </label>
            ))}
          </fieldset>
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
            {user ? "Save Changes" : "Send Invitation"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function DeactivateModal({ user, onClose, onSaved }) {
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");

  async function confirm() {
    setFailure("");
    setBusy(true);
    try {
      onSaved(await api.deactivateUser(user.id));
    } catch (error) {
      setFailure(messageOf(error));
      setBusy(false);
    }
  }

  return (
    <Modal
      title={`Deactivate ${user.fullName}?`}
      onClose={onClose}
      width={420}
      footer={
        <>
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="danger" className="!h-10" disabled={busy} onClick={confirm}>
            Deactivate
          </Button>
        </>
      }
    >
      <p className="text-sm leading-[1.5] text-subtle">They are signed out everywhere and can't sign in again until you reactivate them.</p>
      {failure && (
        <p role="alert" className="mt-3 text-[12px] font-medium leading-[1.5] text-danger">
          {failure}
        </p>
      )}
    </Modal>
  );
}

export default function UsersView({ currentUser, onCurrentUserChange, openMenu, setOpenMenu, menusRef }) {
  const [users, setUsers] = useState(null); // null until loaded
  const [roles, setRoles] = useState([]);
  const [failure, setFailure] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState(statusOptions[0]);
  const [dialog, setDialog] = useState(null); // { type: "invite" | "edit" | "deactivate", user }
  const [busyId, setBusyId] = useState(null);
  const [actionFailure, setActionFailure] = useState("");
  const [toast, showToast] = useToast();

  const load = useCallback(() => {
    setFailure("");
    Promise.all([api.getUsers(), api.getRoles()]).then(
      ([userList, roleList]) => {
        setUsers(userList);
        setRoles(roleList);
      },
      (error) => setFailure(messageOf(error)),
    );
  }, []);

  useEffect(load, [load]);

  function saved(user, message) {
    setUsers((current) => [...current.filter((item) => item.id !== user.id), user].sort((a, b) => a.fullName.localeCompare(b.fullName)));
    // The page header shows the signed-in user's name too.
    if (user.id === currentUser.id) onCurrentUserChange({ ...currentUser, fullName: user.fullName, jobTitle: user.jobTitle });
    setDialog(null);
    setActionFailure("");
    showToast(message);
  }

  async function run(user, action, message) {
    setActionFailure("");
    setBusyId(user.id);
    try {
      const updated = await action(user.id);
      saved(updated, message(updated));
    } catch (error) {
      setActionFailure(messageOf(error));
    } finally {
      setBusyId(null);
    }
  }

  if (!users) {
    return (
      <Card>
        {failure ? (
          <div role="alert" className="flex flex-col items-center gap-4 py-10 text-center text-sm text-subtle">
            <p>{failure}</p>
            <Button onClick={load}>Try Again</Button>
          </div>
        ) : (
          <p role="status" className="py-10 text-center text-sm text-muted">
            Loading users...
          </p>
        )}
      </Card>
    );
  }

  const text = query.trim().toLowerCase();
  const rows = users.filter(
    (user) => (status === statusOptions[0] || statuses[user.status].label === status) && (!text || `${user.fullName} ${user.email} ${user.jobTitle ?? ""} ${user.role.name}`.toLowerCase().includes(text)),
  );
  const rowButton = "!h-8 px-3 text-[12px]";

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <SearchBox value={query} onChange={setQuery} placeholder="Search name, email or role..." className="w-full sm:w-[280px]" />
        <Filter id="user-status" value={status} options={statusOptions} onChange={setStatus} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Button variant="primary" icon="plus" className="ml-auto" onClick={() => setDialog({ type: "invite" })}>
          Invite User
        </Button>
      </div>

      {actionFailure && (
        <div role="alert">
          <Banner>{actionFailure}</Banner>
        </div>
      )}

      <Card title="Users" subtitle={`${users.length} in ${currentUser.companyName}`}>
        <Table head={["Name", "Role", "Branches", "Status", "Last Active", "Actions"]} minWidth={860}>
          {rows.map((user) => {
            const isSelf = user.id === currentUser.id;
            const busy = busyId === user.id;
            return (
              <tr key={user.id} className={tr}>
                <td className={td}>
                  <p className="font-medium">
                    {user.fullName}
                    {isSelf && <span className="font-normal text-muted"> (you)</span>}
                  </p>
                  <p className="text-muted">{user.jobTitle ? `${user.email} · ${user.jobTitle}` : user.email}</p>
                </td>
                <td className={td}>{user.role.name}</td>
                <td className={td}>{user.allBranches ? "All branches" : branchCount(user.branchIds.length)}</td>
                <td className={td}>
                  <Pill tone={statuses[user.status].tone}>{statuses[user.status].label}</Pill>
                </td>
                <td className={td}>{formatDate(user.lastActiveAt)}</td>
                <td className={td}>
                  <div className="flex gap-2">
                    <Button variant="ghost" className={rowButton} disabled={busy} onClick={() => setDialog({ type: "edit", user })}>
                      Edit
                    </Button>
                    {user.status === "invited" && (
                      <Button variant="ghost" className={rowButton} disabled={busy} onClick={() => run(user, api.resendInvitation, () => `Invitation sent again to ${user.email}`)}>
                        Resend Invitation
                      </Button>
                    )}
                    {user.status === "deactivated" ? (
                      <Button
                        variant="ghost"
                        className={rowButton}
                        disabled={busy}
                        onClick={() => run(user, api.reactivateUser, (updated) => (updated.status === "invited" ? `${user.fullName} reactivated. Send them a new invitation.` : `${user.fullName} reactivated`))}
                      >
                        Reactivate
                      </Button>
                    ) : (
                      !isSelf && (
                        <Button variant="ghost" className={`${rowButton} !text-danger`} disabled={busy} onClick={() => setDialog({ type: "deactivate", user })}>
                          Deactivate
                        </Button>
                      )
                    )}
                  </div>
                </td>
              </tr>
            );
          })}
          {!rows.length && (
            <tr>
              <td colSpan={6} className={`${td} py-8 text-center text-muted`}>
                No users match your search.
              </td>
            </tr>
          )}
        </Table>
      </Card>

      {dialog?.type === "invite" && <UserModal user={null} roles={roles} onClose={() => setDialog(null)} onSaved={(user) => saved(user, `Invitation sent to ${user.email}`)} />}
      {dialog?.type === "edit" && <UserModal user={dialog.user} isSelf={dialog.user.id === currentUser.id} roles={roles} onClose={() => setDialog(null)} onSaved={(user) => saved(user, `${user.fullName} updated`)} />}
      {dialog?.type === "deactivate" && <DeactivateModal user={dialog.user} onClose={() => setDialog(null)} onSaved={(user) => saved(user, `${user.fullName} deactivated`)} />}
      {toast}
    </div>
  );
}
