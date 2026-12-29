import { useRef, useState } from "react";
import Menu from "./Menu";
import { branchFull } from "./kit";
import { useBranches } from "../branches";
import { formatNumber } from "../dashboardData";

// Monthly net-sales targets per branch, as { year: { branchId: [12 amounts] } }. Mock storage
// in localStorage until the backend exists.
const STORAGE_KEY = "brancheye.budgets.v3";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const thisYear = new Date().getFullYear();
const years = [thisYear - 1, thisYear, thisYear + 1].map(String);

// Starting targets from the Figma "Budgets" frame (flat per month).
const figmaMonthly = { "Dammam 01": 600000, "Jeddah 01": 1100000, "Riyadh 01": 1350000, "Riyadh 02": 900000 };

// The branch's name in the template: without the characters that separate its columns.
const csvName = (branch) => branch.label.replace(/[,;\t"]+/g, " ").trim();

const inK = (value) => (value ? `${formatNumber(Math.round(value / 1000))}K` : "");

function loadAll() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) ?? {};
  } catch {
    return {};
  }
}

function yearValues(all, year, branches) {
  return Object.fromEntries(branches.map((branch) => [branch.id, all[year]?.[branch.id] ?? MONTHS.map(() => figmaMonthly[branch.mockName])]));
}

function sum(list) {
  return list.reduce((total, value) => total + (Number(value) || 0), 0);
}

function downloadCsv(name, lines) {
  // BOM so Excel opens it as UTF-8.
  const blob = new Blob(["﻿" + lines.map((line) => line.join(",")).join("\n")], { type: "text/csv;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

// Reads the filled template. Any problem rejects the whole file, so nothing is
// half-applied.
function parseBudgetCsv(text, branches) {
  const rows = text
    .replace(/^﻿/, "")
    .split(/\r?\n/)
    .map((line) => line.split(/[,;\t]/).map((cell) => cell.trim().replace(/^"|"$/g, "")))
    .filter((cells) => cells.some(Boolean));
  if (rows.length < 2) throw new Error("The file is empty.");
  const header = rows[0].map((cell) => cell.toLowerCase());
  const monthIndex = MONTHS.map((month) => header.indexOf(month.toLowerCase()));
  if (header[0] !== "branch" || monthIndex.some((index) => index === -1)) {
    throw new Error("The first row must be: Branch, Jan, Feb, ... Dec. Download the template and fill it in.");
  }
  const result = {};
  for (const [lineIndex, cells] of rows.slice(1).entries()) {
    const name = cells[0];
    const line = lineIndex + 2;
    const branch = branches.find((item) => csvName(item) === name);
    if (!branch) throw new Error(`Row ${line}: unknown branch "${name}".`);
    if (result[branch.id]) throw new Error(`Row ${line}: "${name}" appears twice.`);
    result[branch.id] = monthIndex.map((index, month) => {
      const raw = (cells[index] ?? "").replace(/\s/g, "");
      if (raw === "") return 0;
      const value = Number(raw);
      if (!Number.isFinite(value) || value < 0) throw new Error(`Row ${line}, ${MONTHS[month]}: "${cells[index]}" is not a valid amount.`);
      return Math.round(value);
    });
  }
  const missing = branches.filter((branch) => !result[branch.id]);
  if (missing.length) throw new Error(`Missing branches: ${missing.map(csvName).join(", ")}.`);
  return result;
}

export default function BudgetsView({ openMenu, setOpenMenu, menusRef }) {
  const { branches } = useBranches();
  const [year, setYear] = useState(String(thisYear));
  const [saved, setSaved] = useState(loadAll);
  const [edits, setEdits] = useState({}); // the unsaved rows, by branch id
  const [message, setMessage] = useState(null);
  const fileRef = useRef(null);

  const current = yearValues(saved, year, branches);
  const draft = { ...current, ...edits };
  const dirty = JSON.stringify(draft) !== JSON.stringify(current);

  function chooseYear(value) {
    setOpenMenu(null);
    if (value === year) return;
    if (dirty && !window.confirm("You have unsaved changes. Discard them?")) return;
    setYear(value);
    setEdits({});
    setMessage(null);
  }

  function setCell(id, month, text) {
    // Cells show thousands ("600K"), so typed digits are thousands too.
    const value = (Number(text.replace(/[^\d]/g, "")) || 0) * 1000;
    setEdits((rows) => ({ ...rows, [id]: (rows[id] ?? current[id]).map((old, index) => (index === month ? value : old)) }));
    setMessage(null);
  }

  function save() {
    const next = { ...saved, [year]: { ...saved[year], ...draft } };
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    setSaved(next);
    setEdits({});
    setMessage({ tone: "ok", text: `Budgets for ${year} saved.` });
  }

  function downloadTemplate() {
    const lines = [["Branch", ...MONTHS], ...branches.map((branch) => [csvName(branch), ...MONTHS.map(() => "")])];
    downloadCsv(`budget-template-${year}.csv`, lines);
  }

  async function upload(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    try {
      if (!/\.(csv|txt)$/i.test(file.name)) throw new Error("Save the sheet as CSV (File → Save As → CSV) and upload that file.");
      setEdits(parseBudgetCsv(await file.text(), branches));
      setMessage({ tone: "ok", text: `Loaded "${file.name}". Review the numbers, then Save Changes.` });
    } catch (error) {
      setMessage({ tone: "error", text: `Nothing was loaded. ${error.message}` });
    }
  }

  const monthTotals = MONTHS.map((_, month) => sum(branches.map((branch) => draft[branch.id][month])));
  const grandTotal = sum(monthTotals);

  const button = "inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-[#F8F6F6] px-3 text-sm font-medium text-primary hover:bg-white";

  return (
    <div className="flex flex-col">
      <div ref={menusRef} className="flex flex-wrap items-center gap-4">
        <Menu open={openMenu === "year"} label={year} onToggle={() => setOpenMenu(openMenu === "year" ? null : "year")} options={years} onSelect={chooseYear} />
        <p className="text-[12px] leading-[1.5] text-muted">Monthly net sales target per branch in SAR (excl. VAT)</p>
        <div className="ml-auto flex flex-wrap items-center gap-3">
          <button type="button" onClick={downloadTemplate} className={button}>
            Download Excel
            <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none" />
          </button>
          <button type="button" onClick={() => fileRef.current?.click()} className={button}>
            Upload Excel
            <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none rotate-180" />
          </button>
          <input ref={fileRef} type="file" accept=".csv,text/csv" className="hidden" onChange={upload} />
          <button type="button" onClick={save} disabled={!dirty} className="inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-medium text-white hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-60">
            Save Changes
          </button>
        </div>
      </div>

      {message && (
        <p role="status" className={`mt-4 rounded-xl px-4 py-3 text-sm ${message.tone === "error" ? "bg-[#FDECEE] text-[#B00020]" : "bg-[#E3F7E4] text-[#359839]"}`}>
          {message.text}
        </p>
      )}

      <article className="mt-6 rounded-[20px] bg-white/80 p-6">
        <h2 className="text-sm font-semibold leading-[1.5]">{year} Monthly Branch Targets (SAR)</h2>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full border-collapse text-left text-[12px]">
            <thead>
              <tr className="border-b border-line text-muted">
                <th className="h-10 pr-3 font-medium">Branch</th>
                {MONTHS.map((month) => (
                  <th key={month} className="h-10 px-1 text-center font-medium">{month}</th>
                ))}
                <th className="h-10 pl-3 text-right font-medium">Annual Total</th>
              </tr>
            </thead>
            <tbody>
              {branches.map(({ id, label }) => (
                <tr key={id} className="border-b border-line/70">
                  <td className="h-[55px] whitespace-nowrap pr-3 font-medium text-ink">{branchFull(label)}</td>
                  {draft[id].map((value, month) => (
                    <td key={MONTHS[month]} className="h-[55px] px-1">
                      <input
                        type="text"
                        inputMode="numeric"
                        aria-label={`${label} ${MONTHS[month]} ${year} target (thousands)`}
                        value={inK(value)}
                        placeholder="0K"
                        onChange={(event) => setCell(id, month, event.target.value)}
                        onFocus={(event) => event.target.select()}
                        className="h-8 w-[60px] rounded-lg border border-line bg-white text-center tabular-nums text-ink outline-none focus:border-primary"
                      />
                    </td>
                  ))}
                  <td className="h-[55px] whitespace-nowrap pl-3 text-right font-medium tabular-nums text-ink">SAR {formatNumber(sum(draft[id]))}</td>
                </tr>
              ))}
              <tr>
                <td className="h-[55px] pr-3 font-semibold text-secondary">Total Network</td>
                {monthTotals.map((total, month) => (
                  <td key={MONTHS[month]} className="h-[55px] px-1 text-center font-semibold tabular-nums text-secondary">{inK(total)}</td>
                ))}
                <td className="h-[55px] whitespace-nowrap pl-3 text-right font-semibold tabular-nums text-secondary">SAR {formatNumber(grandTotal)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>
    </div>
  );
}
