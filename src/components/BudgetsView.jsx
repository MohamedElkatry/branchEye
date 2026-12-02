import { useRef, useState } from "react";
import Menu from "./Menu";
import { formatNumber, performanceRows } from "../dashboardData";

// Monthly net-sales targets per branch. Mock storage in localStorage until the
// backend exists.
const STORAGE_KEY = "brancheye.budgets";
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const branchNames = performanceRows.map((row) => row.name);
const thisYear = new Date().getFullYear();
const years = [thisYear - 1, thisYear, thisYear + 1].map(String);

// Ramadan/Eid and summer move sales, so the starting targets are not flat.
const season = [0.95, 0.9, 1.05, 0.95, 1.0, 0.92, 0.88, 0.9, 1.0, 1.02, 1.0, 1.08];

function defaultYear() {
  const result = {};
  for (const row of performanceRows) {
    const monthly = row.salesSar / (row.budget / 100);
    result[row.name] = season.map((factor) => Math.round((monthly * factor) / 10000) * 10000);
  }
  return result;
}

function loadAll() {
  try {
    return JSON.parse(localStorage.getItem(STORAGE_KEY)) ?? {};
  } catch {
    return {};
  }
}

function yearValues(all, year) {
  return { ...defaultYear(), ...all[year] };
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
function parseBudgetCsv(text) {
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
    if (!branchNames.includes(name)) throw new Error(`Row ${line}: unknown branch "${name}".`);
    if (result[name]) throw new Error(`Row ${line}: "${name}" appears twice.`);
    result[name] = monthIndex.map((index, month) => {
      const raw = (cells[index] ?? "").replace(/\s/g, "");
      if (raw === "") return 0;
      const value = Number(raw);
      if (!Number.isFinite(value) || value < 0) throw new Error(`Row ${line}, ${MONTHS[month]}: "${cells[index]}" is not a valid amount.`);
      return Math.round(value);
    });
  }
  const missing = branchNames.filter((name) => !result[name]);
  if (missing.length) throw new Error(`Missing branches: ${missing.join(", ")}.`);
  return result;
}

export default function BudgetsView({ openMenu, setOpenMenu, menusRef }) {
  const [year, setYear] = useState(String(thisYear));
  const [saved, setSaved] = useState(loadAll);
  const [draft, setDraft] = useState(() => yearValues(loadAll(), String(thisYear)));
  const [message, setMessage] = useState(null);
  const fileRef = useRef(null);

  const dirty = JSON.stringify(draft) !== JSON.stringify(yearValues(saved, year));

  function chooseYear(value) {
    setOpenMenu(null);
    if (value === year) return;
    if (dirty && !window.confirm("You have unsaved changes. Discard them?")) return;
    setYear(value);
    setDraft(yearValues(saved, value));
    setMessage(null);
  }

  function setCell(name, month, text) {
    const value = Number(text.replace(/[^\d]/g, "")) || 0;
    setDraft((current) => ({ ...current, [name]: current[name].map((old, index) => (index === month ? value : old)) }));
    setMessage(null);
  }

  function save() {
    const next = { ...saved, [year]: draft };
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    setSaved(next);
    setMessage({ tone: "ok", text: `Budgets for ${year} saved.` });
  }

  function downloadTemplate() {
    const lines = [["Branch", ...MONTHS], ...branchNames.map((name) => [name, ...MONTHS.map(() => "")])];
    downloadCsv(`budget-template-${year}.csv`, lines);
  }

  async function upload(event) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    try {
      if (!/\.(csv|txt)$/i.test(file.name)) throw new Error("Save the sheet as CSV (File → Save As → CSV) and upload that file.");
      setDraft(parseBudgetCsv(await file.text()));
      setMessage({ tone: "ok", text: `Loaded "${file.name}". Review the numbers, then Save Changes.` });
    } catch (error) {
      setMessage({ tone: "error", text: `Nothing was loaded. ${error.message}` });
    }
  }

  const monthTotals = MONTHS.map((_, month) => sum(branchNames.map((name) => draft[name][month])));
  const grandTotal = sum(monthTotals);

  return (
    <div className="flex flex-col">
      <div ref={menusRef} className="flex flex-wrap items-center gap-4">
        <Menu
          open={openMenu === "year"}
          label={`Budget Year ${year}`}
          onToggle={() => setOpenMenu(openMenu === "year" ? null : "year")}
          options={years}
          onSelect={chooseYear}
        />
        <div className="ml-auto flex flex-wrap items-center gap-3">
          <button type="button" onClick={downloadTemplate} className="inline-flex h-11 items-center gap-2 rounded-xl border border-[#E2DFDF] bg-[#F8F6F6] p-3 text-sm font-medium text-[#4E505A]">
            Download Template
            <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none" />
          </button>
          <button type="button" onClick={() => fileRef.current?.click()} className="inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-[#F8F6F6] p-3 text-sm font-medium text-primary">
            Upload Filled Sheet
            <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none rotate-180" />
          </button>
          <input ref={fileRef} type="file" accept=".csv,text/csv" className="hidden" onChange={upload} />
          <button
            type="button"
            onClick={save}
            disabled={!dirty}
            className="inline-flex h-11 items-center rounded-xl bg-primary px-4 text-sm font-medium text-white hover:bg-primary-hover disabled:cursor-not-allowed disabled:opacity-40"
          >
            Save Changes
          </button>
        </div>
      </div>

      {message && (
        <p role="status" className={`mt-4 rounded-xl px-4 py-3 text-sm ${message.tone === "error" ? "bg-[#FDECEE] text-[#B00020]" : "bg-[#E3F7E4] text-[#2B792E]"}`}>
          {message.text}
        </p>
      )}

      <article className="mt-6 rounded-[20px] bg-white/80 p-6">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold leading-[1.5]">Monthly Net Sales Targets (SAR)</h2>
            <p className="text-[12px] leading-[1.5] text-black/50">One row per branch, one column per month. Click a cell to edit.</p>
          </div>
          <p className="text-[12px] leading-[1.5] text-black/50">
            {year} total: <span className="text-[18px] font-semibold text-ink">SAR {formatNumber(grandTotal)}</span>
            {dirty && <span className="ml-3 rounded-lg bg-[#FFF5E6] px-2 py-0.5 text-[#BF7200]">Unsaved changes</span>}
          </p>
        </div>
        <div className="mt-4 overflow-x-auto">
          <table className="border-separate border-spacing-0 text-left text-sm">
            <thead>
              <tr className="text-[12px] font-medium text-black/50">
                <th className="sticky left-0 z-10 h-10 min-w-[120px] border-b border-[#E2DFDF] bg-white pr-3 font-medium">Branch</th>
                {MONTHS.map((month) => (
                  <th key={month} className="h-10 border-b border-[#E2DFDF] px-1.5 font-medium">{month}</th>
                ))}
                <th className="h-10 border-b border-l border-[#E2DFDF] px-3 text-sm font-semibold text-ink">Year Total</th>
              </tr>
            </thead>
            <tbody>
              {branchNames.map((name) => (
                <tr key={name}>
                  <td className="sticky left-0 z-10 h-[52px] bg-white pr-3 font-semibold">{name}</td>
                  {draft[name].map((value, month) => (
                    <td key={MONTHS[month]} className="h-[52px] px-1.5">
                      <input
                        type="text"
                        inputMode="numeric"
                        aria-label={`${name} ${MONTHS[month]} ${year} target`}
                        value={value ? formatNumber(value) : ""}
                        placeholder="0"
                        onChange={(event) => setCell(name, month, event.target.value)}
                        onFocus={(event) => event.target.select()}
                        className="h-9 w-[96px] rounded-lg border border-[#E2DFDF] bg-white px-2 text-right tabular-nums outline-none focus:border-primary"
                      />
                    </td>
                  ))}
                  <td className="h-[52px] whitespace-nowrap border-l border-[#E2DFDF] px-3 text-right font-semibold tabular-nums">{formatNumber(sum(draft[name]))}</td>
                </tr>
              ))}
              <tr className="text-[12px]">
                <td className="sticky left-0 z-10 h-[52px] border-t border-[#E2DFDF] bg-white pr-3 text-sm font-semibold">Total</td>
                {monthTotals.map((total, month) => (
                  <td key={MONTHS[month]} className="h-[52px] whitespace-nowrap border-t border-[#E2DFDF] px-1.5 text-right font-medium tabular-nums">{formatNumber(total)}</td>
                ))}
                <td className="h-[52px] whitespace-nowrap border-l border-t border-[#E2DFDF] px-3 text-right text-sm font-semibold tabular-nums">{formatNumber(grandTotal)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </article>
    </div>
  );
}
