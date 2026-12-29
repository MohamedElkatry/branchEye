import { useState } from "react";
import { changePassword } from "../auth/api";
import { MIN_PASSWORD_LENGTH } from "../auth/authKit";
import { useBranches } from "../branches";
import CompanyLists from "./CompanyLists";
import TargetsForm from "./TargetsForm";
import { Button, Card, Field, Icon, Modal, Pill, Tabs, branchFull, inputClass, useToast } from "./kit";

// Settings page as in the Figma "Settings — Account & Security" and
// "Settings — Notifications" frames. Front-end only, except Change Password and who is signed in.
// Admins also get the company's targets, alert limits and lists, which aren't in Figma yet.

const personalTabs = ["Account & Security", "Notifications"];
const companyTabs = ["Targets & Alerts", "Lists"];

function Switch({ on, onToggle, label }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} onClick={onToggle} className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${on ? "bg-primary" : "bg-[#D5D8DD]"}`}>
      <span className={`absolute top-0.5 size-5 rounded-full bg-white shadow transition-[left] ${on ? "left-[22px]" : "left-0.5"}`} />
    </button>
  );
}

function PasswordInput({ label, value, onChange }) {
  const [show, setShow] = useState(false);
  return (
    <Field label={label}>
      <span className="relative block">
        <input type={show ? "text" : "password"} value={value} onChange={(event) => onChange(event.target.value)} autoComplete="new-password" className={`${inputClass} pr-10`} />
        <button type="button" onClick={() => setShow((current) => !current)} aria-label={show ? "Hide password" : "Show password"} className="absolute top-1/2 right-2 -translate-y-1/2 rounded-md p-1 text-muted hover:bg-[#F1F1F1]">
          <Icon name="eye" className="size-4" />
        </button>
      </span>
    </Field>
  );
}

function ChangePasswordModal({ onClose, onDone }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const error = !current || !next ? "" : next.length < MIN_PASSWORD_LENGTH ? `New password must be at least ${MIN_PASSWORD_LENGTH} characters.` : confirm && confirm !== next ? "Passwords do not match." : next === current ? "New password must be different from the current one." : "";
  const ready = current && next.length >= MIN_PASSWORD_LENGTH && confirm === next && next !== current;

  async function save() {
    setFailure("");
    setBusy(true);
    try {
      await changePassword(current, next);
      onDone();
    } catch (problem) {
      setFailure([problem.message, ...problem.details].join(" "));
      setBusy(false);
    }
  }

  return (
    <Modal
      title="Change Password"
      onClose={onClose}
      width={420}
      footer={
        <>
          <Button variant="secondary" className="!h-10" onClick={onClose}>
            Cancel
          </Button>
          <Button variant="primary" icon="check" disabled={!ready || busy} onClick={save}>
            Update Password
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        <PasswordInput label="Current Password" value={current} onChange={setCurrent} />
        <PasswordInput label="New Password" value={next} onChange={setNext} />
        <PasswordInput label="Confirm New Password" value={confirm} onChange={setConfirm} />
        {(error || failure) && <p role="alert" className="text-[12px] font-medium text-danger">{error || failure}</p>}
      </div>
    </Modal>
  );
}

// The demo has nobody signed in.
const mockUser = { fullName: "Mohammed Al-Qahtani", email: "m.qahtani@brancheye.sa", jobTitle: "Chief Executive Officer", role: { name: "Owner / Super Admin" } };

export default function SettingsView({ user, canManage }) {
  const [tab, setTab] = useState(personalTabs[0]);
  const account = __DEMO_WITHOUT_API__ ? mockUser : user;
  const [profile, setProfile] = useState({ name: account.fullName, email: account.email, phone: "+966 50 482 1920", title: account.jobTitle ?? "", language: "English" });
  const [saved, setSaved] = useState(profile);
  const [password, setPassword] = useState(false);
  const [critical, setCritical] = useState(true);
  const [weekly, setWeekly] = useState(true);
  const [day, setDay] = useState("Sunday");
  const [time, setTime] = useState("09:00");
  const { activeNames } = useBranches();
  const [followed, setFollowed] = useState(() => activeNames.slice(0, 3));
  const [toast, showToast] = useToast();

  // The API says who is signed in, but has no way yet for them to change it.
  const fromApi = !__DEMO_WITHOUT_API__;
  const accountClass = fromApi ? `${inputClass} bg-[#F6F6F6] text-muted` : inputClass;
  const set = (key) => (event) => setProfile((current) => ({ ...current, [key]: event.target.value }));
  const dirty = JSON.stringify(profile) !== JSON.stringify(saved);
  const emailOk = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(profile.email);
  const toggleBranch = (name) => setFollowed((current) => (current.includes(name) ? current.filter((item) => item !== name) : [...current, name]));

  return (
    <div className="flex flex-col gap-6">
      <div>
        <Tabs options={canManage ? [...personalTabs, ...companyTabs] : personalTabs} value={tab} onChange={setTab} label="Settings section" />
      </div>

      {tab === "Account & Security" ? (
        <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[1.6fr_1fr]">
          <Card title="Profile">
            <form
              className="flex flex-col gap-4"
              onSubmit={(event) => {
                event.preventDefault();
                if (!emailOk) return;
                setSaved(profile);
                showToast("Profile saved");
              }}
            >
              <Field label="Full Name">
                <input value={profile.name} onChange={set("name")} readOnly={fromApi} className={accountClass} />
              </Field>
              <Field label="Email" hint={emailOk ? undefined : "Enter a valid email address"}>
                <input type="email" value={profile.email} onChange={set("email")} readOnly={fromApi} className={accountClass} />
              </Field>
              <Field label="Phone">
                <input type="tel" value={profile.phone} onChange={set("phone")} className={inputClass} />
              </Field>
              <Field label="Job Title">
                <input value={profile.title} onChange={set("title")} readOnly={fromApi} className={accountClass} />
              </Field>
              <Field label="Language">
                <select value={profile.language} onChange={set("language")} className={inputClass}>
                  <option>English</option>
                  <option>Arabic</option>
                </select>
              </Field>
              <Field label="Role" hint={fromApi ? "An admin can change your name, job title and role on the Users page." : undefined}>
                <input value={account.role.name} readOnly className={`${inputClass} bg-[#F6F6F6] text-muted`} />
              </Field>
              <div>
                <Button type="submit" variant="primary" icon="check" disabled={!dirty || !emailOk}>
                  Save Changes
                </Button>
              </div>
            </form>
          </Card>

          <Card title="Security & Active Sessions">
            <div className="flex flex-col gap-4">
              <div>
                <Button icon="plus" onClick={() => setPassword(true)}>
                  Change Password
                </Button>
              </div>
              <div>
                <p className="mb-2 text-[12px] font-medium text-muted">Active Sessions</p>
                <div className="flex items-center justify-between gap-3 rounded-xl border border-line px-3 py-2.5">
                  <div>
                    <p className="text-[12px] font-medium leading-[1.5] text-ink">Chrome · Windows</p>
                    <p className="text-[11px] leading-[1.5] text-muted">Riyadh, SA · Current session</p>
                  </div>
                  <Pill tone="success">Active</Pill>
                </div>
              </div>
            </div>
          </Card>
        </section>
      ) : tab === "Targets & Alerts" ? (
        <TargetsForm />
      ) : tab === "Lists" ? (
        <CompanyLists />
      ) : (
        <div className="flex flex-col gap-6">
          <Card title="Alert Emails">
            <ul className="flex flex-col divide-y divide-line/70">
              <li className="flex items-center justify-between gap-4 pb-3">
                <div>
                  <p className="text-[12px] font-medium leading-[1.5] text-ink">Instant Critical Alerts</p>
                  <p className="text-[12px] leading-[1.5] text-muted">Receive immediate email when a POS outage or stockout occurs</p>
                </div>
                <Switch on={critical} onToggle={() => setCritical((value) => !value)} label="Instant critical alerts" />
              </li>
              <li className="flex flex-wrap items-center justify-between gap-4 pt-3">
                <div>
                  <p className="text-[12px] font-medium leading-[1.5] text-ink">Weekly Summary</p>
                  <p className="text-[12px] leading-[1.5] text-muted">Digest of sales, waste, and open AI insights</p>
                </div>
                <div className="flex items-center gap-3">
                  <select value={day} onChange={(event) => setDay(event.target.value)} disabled={!weekly} aria-label="Summary day" className={`${inputClass} h-10 w-[130px] disabled:opacity-50`}>
                    {["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"].map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                  <input type="time" value={time} onChange={(event) => setTime(event.target.value)} disabled={!weekly} aria-label="Summary time" className={`${inputClass} h-10 w-[130px] disabled:opacity-50`} />
                  <Switch on={weekly} onToggle={() => setWeekly((value) => !value)} label="Weekly summary" />
                </div>
              </li>
            </ul>
          </Card>
          <Card title="Followed Branches" subtitle="Select branches included in your alert notifications">
            <div className="flex flex-wrap gap-2">
              {activeNames.map((name) => {
                const on = followed.includes(name);
                return (
                  <button
                    key={name}
                    type="button"
                    aria-pressed={on}
                    onClick={() => toggleBranch(name)}
                    className={`rounded-full px-3 py-1 text-[12px] font-medium leading-[1.5] ${on ? "bg-primary text-white" : "border border-line bg-white text-subtle hover:bg-[#F6F6F6]"}`}
                  >
                    {branchFull(name)}
                    {on && " ✓"}
                  </button>
                );
              })}
            </div>
          </Card>
          <div>
            <Button variant="primary" icon="check" onClick={() => showToast("Notification preferences saved")}>
              Save Preferences
            </Button>
          </div>
        </div>
      )}

      {password && (
        <ChangePasswordModal
          onClose={() => setPassword(false)}
          onDone={() => {
            setPassword(false);
            showToast("Password updated");
          }}
        />
      )}
      {toast}
    </div>
  );
}
