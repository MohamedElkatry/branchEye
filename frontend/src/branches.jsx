import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { getBranches, messageOf } from "./auth/api";
import { AuthLayout } from "./auth/authKit";
import { MessageScreen } from "./auth/screens";
import { branchFull, inputClass } from "./components/kit";

// The company's branches, loaded once after sign-in and shared by every page.
//
// Most pages still show mock figures, written for these four branches. Until the API has real ones,
// each of the company's branches borrows the figures of one of them. Its id decides which, so every
// user sees the same figures for it, whichever branches they can see.
const mockNames = ["Jeddah 01", "Riyadh 01", "Riyadh 02", "Dammam 01"];
const mockName = `(?:${mockNames.join("|")})`;
const separator = "(?:, | & | and )";
const mockList = new RegExp(`${mockName}(?:${separator}${mockName})*`, "g");

const demoBranches = mockNames.map((name, index) => ({ id: index + 1, code: "", name, isActive: true }));

const byName = (a, b) => a.name.localeCompare(b.name);
const mentionsMock = (row) => Object.values(row).some((value) => typeof value === "string" && value.search(mockList) !== -1);

export const shortTime = (value) => value?.slice(0, 5) ?? ""; // the API sends HH:mm:ss
export const hoursOf = (branch) => (branch.opensAt ? `${shortTime(branch.opensAt)} – ${shortTime(branch.closesAt)}` : "—");

const BranchesContext = createContext(null);

export function BranchesProvider({ children }) {
  const [list, setList] = useState(__DEMO_WITHOUT_API__ ? demoBranches : null); // null until loaded
  const [failure, setFailure] = useState("");

  // Also called when the Branches page opens, to pick up what other admins changed.
  const refresh = useCallback(() => {
    if (__DEMO_WITHOUT_API__) return;
    setFailure("");
    getBranches().then(setList, (error) => setFailure(messageOf(error)));
  }, []);

  useEffect(refresh, [refresh]);

  // Puts a branch that was just added or edited in the list.
  const saveBranch = useCallback((branch) => setList((current) => [...current.filter((item) => item.id !== branch.id), branch].sort(byName)), []);

  const value = useMemo(() => list && { ...describe(list), refresh, saveBranch }, [list, refresh, saveBranch]);

  if (value) return <BranchesContext value={value}>{children}</BranchesContext>;
  if (!failure) return <div className="min-h-screen" role="status" aria-label="Loading branches" />;
  return (
    <AuthLayout>
      <MessageScreen title="We couldn't load your branches" action="Try Again" onAction={refresh}>
        {failure}
      </MessageScreen>
    </AuthLayout>
  );
}

function describe(list) {
  // Only the code is unique, so branches that share a name show it too. Pages use the label as the branch's key.
  const count = (name) => list.filter((item) => item.name === name).length;
  const branches = list.map((item) => ({ ...item, label: count(item.name) > 1 ? `${item.name} (${item.code})` : item.name }));
  const added = [...branches].sort((a, b) => a.id - b.id);
  added.forEach((item) => (item.mockName = mockNames[(item.id - 1) % mockNames.length]));

  const labelOf = (name) => (added.find((item) => item.mockName === name) ?? added[mockNames.indexOf(name) % added.length]).label;

  // Mock text, with the company's branches in place of the mock ones.
  const text = (value) =>
    value.replace(mockList, (found) => {
      if (!added.length) return "your branch";
      const labels = found.split(new RegExp(separator)).map(labelOf);
      return [...new Set(labels)].join(found.match(separator)?.[0]);
    });

  return {
    branches, // by name, each with its label
    names: branches.map((item) => item.label), // for filters: closed branches keep their past figures
    activeNames: branches.filter((item) => item.isActive).map((item) => item.label), // for new records
    text,

    // Mock figures with one row per branch: one row for each of the company's branches. key: the field with the name.
    figures: (rows, key = "name") =>
      rows.flatMap((row) => added.filter((item) => item.mockName === row[key]).map((item) => ({ ...row, [key]: item.label, mockName: item.mockName }))),

    // Mock records, such as orders or alerts: all of them, spread over the company's branches.
    records: (rows) =>
      (added.length ? rows : rows.filter((row) => !mentionsMock(row))).map((row) =>
        Object.fromEntries(Object.entries(row).map(([field, value]) => [field, typeof value === "string" ? text(value) : value])),
      ),
  };
}

export const useBranches = () => useContext(BranchesContext);

// The branch of a new record. value: one of activeNames, or "" when the company has none.
export function BranchSelect({ value, onChange }) {
  const { activeNames } = useBranches();
  return (
    <select value={value} onChange={(event) => onChange(event.target.value)} disabled={!activeNames.length} className={`${inputClass} disabled:bg-[#F6F6F6] disabled:text-muted`}>
      {!activeNames.length && <option value="">No open branches yet</option>}
      {activeNames.map((name) => (
        <option key={name} value={name}>
          {branchFull(name)}
        </option>
      ))}
    </select>
  );
}
