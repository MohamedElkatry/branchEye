import { useEffect, useState } from "react";
import Menu from "./Menu";

// Shared building blocks for the dashboard pages, matched to the Figma
// "UI Design" page: white 20px cards, 12px body text, pill status tags,
// KPI cards with an outline icon in the top-right corner.

const paths = {
  clock: "M12 7v5l3 2 M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z",
  calendar: "M4 7h16v13H4z M4 11h16 M8 3v4 M16 3v4",
  chart: "M4 20V4 M4 20h16 M8 16v-4 M12 16V8 M16 16v-6",
  trend: "M4 16l5-5 4 3 7-7 M15 7h5v5",
  timer: "M12 13l3-3 M12 22a8 8 0 1 0 0-16 8 8 0 0 0 0 16z M9 2h6",
  info: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 11v5 M12 8h.01",
  store: "M4 10h16 M5 10V20h14V10 M4 10l2-6h12l2 6 M10 20v-5h4v5",
  check: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M8 12l3 3 5-6",
  sync: "M20 11a8 8 0 0 0-14.6-4.5L4 8 M4 4v4h4 M4 13a8 8 0 0 0 14.6 4.5L20 16 M20 20v-4h-4",
  layers: "M12 3l9 4.5-9 4.5-9-4.5z M3 12l9 4.5 9-4.5 M3 16.5l9 4.5 9-4.5",
  moneybag: "M9 3h6l-1.5 3h-3z M10.5 6C6 8 4 12 4 15a6 6 0 0 0 6 6h4a6 6 0 0 0 6-6c0-3-2-7-6.5-9 M12 10v8 M14 11.5h-2.5a1.5 1.5 0 0 0 0 3h1a1.5 1.5 0 0 1 0 3H10",
  cash: "M3 7h18v10H3z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M6 10v4 M18 10v4",
  plus: "M12 5v14 M5 12h14",
  search: "M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z M20 20l-4-4",
  download: "M12 4v11 M7 10l5 5 5-5 M5 20h14",
  alert: "M12 3l10 18H2z M12 10v4 M12 17h.01",
  box: "M3 7l9-4 9 4-9 4z M3 7v10l9 4 9-4V7 M12 11v10",
  trash: "M4 7h16 M9 7V4h6v3 M6 7l1 13h10l1-13",
  cart: "M3 4h2l3 11h11l2-8H6 M9 20h.01 M18 20h.01",
  truck: "M3 6h11v10H3z M14 10h4l3 3v3h-7 M7 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M17 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  users: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M2 21a7 7 0 0 1 14 0 M17 4a4 4 0 0 1 0 7 M19 15a6 6 0 0 1 3 6",
  file: "M6 3h9l4 4v14H6z M14 3v5h5 M9 13h7 M9 17h7",
  scale: "M12 4v16 M6 20h12 M5 8h14 M5 8l-3 7h6z M19 8l-3 7h6z",
  sparkle: "M12 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2z",
  close: "M6 6l12 12 M18 6L6 18",
  wallet: "M4 7h15v12H4z M4 7l12-3v3 M15 13h2",
  tag: "M3 12V4h8l10 10-8 8z M8 8h.01",
  arrowRight: "M5 12h14 M13 6l6 6-6 6",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12z M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  link: "M10 14a4 4 0 0 0 6 0l3-3a4 4 0 0 0-6-6l-1 1 M14 10a4 4 0 0 0-6 0l-3 3a4 4 0 0 0 6 6l1-1",
  pin: "M12 21s7-6 7-12a7 7 0 0 0-14 0c0 6 7 12 7 12z M12 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
};

export function Icon({ name, className = "size-[18px]" }) {
  return (
    <svg viewBox="0 0 24 24" className={`shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={paths[name] ?? paths.info} />
    </svg>
  );
}

export function money(value) {
  return Math.round(value).toLocaleString("en-US");
}

export function Card({ title, subtitle, action, children, className = "", bodyClassName = "" }) {
  return (
    <article className={`flex min-w-0 flex-col gap-4 rounded-[20px] bg-white/80 p-6 ${className}`}>
      {(title || action) && (
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            {title && <h2 className="text-sm font-semibold leading-[1.5] text-ink">{title}</h2>}
            {subtitle && <p className="text-[12px] leading-[1.5] text-muted">{subtitle}</p>}
          </div>
          {action}
        </div>
      )}
      <div className={`min-w-0 ${bodyClassName}`}>{children}</div>
    </article>
  );
}

const noteTone = { up: "text-success", down: "text-danger", warn: "text-warning", muted: "text-muted" };

// note: [tone, text] or plain text
export function KpiCard({ label, value, unit, prefix, icon, note, tone = "muted", boxed = false, children }) {
  return (
    <article className="flex min-w-0 flex-col gap-2 rounded-[20px] bg-white/80 p-5">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-medium leading-[1.5] text-ink">{label}</p>
        {icon && (
          <span className={`flex size-8 items-center justify-center ${boxed ? "rounded-lg bg-[#E3ECF2] text-primary" : "rounded-full text-subtle"}`}>
            <Icon name={icon} className="size-5" />
          </span>
        )}
      </div>
      <p className="text-[24px] font-semibold leading-[1.3] text-ink">
        {prefix && <span className="mr-1 text-[12px] font-medium text-muted">{prefix}</span>}
        {value}
        {unit && <span className="ml-1 text-[12px] font-medium text-muted">{unit}</span>}
      </p>
      {note && <p className={`text-[12px] leading-[1.5] ${noteTone[tone]}`}>{note}</p>}
      {children}
    </article>
  );
}

const pillTone = {
  success: "bg-success-soft text-success",
  danger: "bg-[#FDECEE] text-danger",
  warning: "bg-warning-soft text-warning",
  info: "bg-secondary-soft text-secondary",
  neutral: "bg-[#F1F1F1] text-subtle",
  dark: "bg-primary text-white",
};

export function Pill({ tone = "neutral", children, className = "" }) {
  return <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-0.5 text-[12px] font-medium leading-[1.5] ${pillTone[tone]} ${className}`}>{children}</span>;
}

export const th = "px-3 py-2.5 text-left text-[12px] font-medium leading-[1.5] text-muted whitespace-nowrap";
export const td = "px-3 py-3 text-[12px] leading-[1.5] text-ink";
export const tr = "border-b border-line/70 last:border-0";

export function Table({ head, children, minWidth = 640 }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse" style={{ minWidth }}>
        <thead>
          <tr className="border-b border-line">
            {head.map((label, index) => (
              <th key={`${label}-${index}`} className={th}>
                {label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function SearchBox({ value, onChange, placeholder, className = "" }) {
  return (
    <label className={`flex h-11 items-center gap-2 rounded-xl border border-line bg-white px-3 ${className}`}>
      <Icon name="search" className="size-4 text-muted" />
      <input value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} aria-label={placeholder} className="w-full min-w-0 bg-transparent text-sm outline-none placeholder:text-muted" />
    </label>
  );
}

export function Button({ children, onClick, variant = "outline", icon, className = "", type = "button", disabled }) {
  const styles = {
    outline: "border border-primary bg-[#F8F6F6] text-primary hover:bg-white",
    primary: "bg-primary text-white hover:bg-primary-hover",
    ghost: "border border-line bg-white text-subtle hover:bg-[#F6F6F6]",
    danger: "bg-danger text-white hover:opacity-90",
  };
  return (
    <button type={type} onClick={onClick} disabled={disabled} className={`inline-flex h-11 items-center justify-center gap-2 whitespace-nowrap rounded-xl px-4 text-sm font-medium leading-[1.5] disabled:opacity-50 ${styles[variant]} ${className}`}>
      {icon && <Icon name={icon} className="size-[18px]" />}
      {children}
    </button>
  );
}

// A filter dropdown that keeps its own open state through App's openMenu.
export function Filter({ id, value, options, onChange, openMenu, setOpenMenu }) {
  return (
    <Menu
      open={openMenu === id}
      label={value}
      onToggle={() => setOpenMenu(openMenu === id ? null : id)}
      options={options}
      onSelect={(option) => {
        onChange(option);
        setOpenMenu(null);
      }}
    />
  );
}

export function downloadCsv(name, rows) {
  const text = rows.map((row) => row.map((cell) => `"${String(cell).replace(/"/g, '""')}"`).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}

export function useToast() {
  const [message, setMessage] = useState("");
  useEffect(() => {
    if (!message) return undefined;
    const timer = setTimeout(() => setMessage(""), 3000);
    return () => clearTimeout(timer);
  }, [message]);
  const node = message ? (
    <div role="status" className="fixed bottom-6 right-6 z-[60] inline-flex items-center gap-2 rounded-xl bg-primary px-4 py-2.5 text-[12px] font-medium leading-[1.5] text-white shadow-lg">
      <span className="size-2 rounded-full bg-[#4ADE80]" aria-hidden="true" />
      {message}
    </div>
  ) : null;
  return [node, setMessage];
}

function useEscape(onClose) {
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
}

export function Modal({ title, subtitle, onClose, children, footer, width = 520, plain = false }) {
  useEscape(onClose);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <button type="button" aria-label="Close" onClick={onClose} className="absolute inset-0 bg-[#3C4A5A]/40" />
      <div role="dialog" aria-modal="true" aria-label={title} className="relative flex max-h-[90vh] w-full flex-col overflow-hidden rounded-[20px] bg-white shadow-[0_16px_40px_rgba(38,38,38,0.16)]" style={{ maxWidth: width }}>
        <div className={`flex items-start justify-between gap-3 px-6 ${plain ? "pt-6 pb-1" : "border-b border-line py-4"}`}>
          <div>
            <h2 className="text-base font-semibold leading-[1.5] text-ink">{title}</h2>
            {subtitle && <p className="text-[12px] leading-[1.5] text-muted">{subtitle}</p>}
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1 text-subtle hover:bg-[#F1F1F1]">
            <Icon name="close" className="size-5" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
        {footer && <div className={`flex justify-end gap-3 px-6 ${plain ? "pt-1 pb-6" : "border-t border-line py-4"}`}>{footer}</div>}
      </div>
    </div>
  );
}

export function Drawer({ title, header, onClose, children, footer, width = 560 }) {
  useEscape(onClose);
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button type="button" aria-label="Close" onClick={onClose} className="absolute inset-0 bg-[#3C4A5A]/40" />
      <aside role="dialog" aria-modal="true" aria-label={title} className="relative flex h-full w-full flex-col bg-white shadow-[-8px_0_24px_rgba(38,38,38,0.08)]" style={{ maxWidth: width }}>
        <div className="flex items-start justify-between gap-3 border-b border-line px-6 py-4">
          {header ?? <h2 className="text-base font-semibold leading-[1.5] text-ink">{title}</h2>}
          <button type="button" onClick={onClose} aria-label="Close" className="rounded-lg p-1 text-subtle hover:bg-[#F1F1F1]">
            <Icon name="close" className="size-5" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
        {footer && <div className="flex justify-end gap-3 border-t border-line px-6 py-4">{footer}</div>}
      </aside>
    </div>
  );
}

export function Field({ label, children, hint }) {
  return (
    <label className="flex flex-col gap-1.5">
      <span className="text-[12px] font-medium leading-[1.5] text-subtle">{label}</span>
      {children}
      {hint && <span className="text-[11px] leading-[1.5] text-muted">{hint}</span>}
    </label>
  );
}

export const inputClass = "h-11 w-full rounded-xl border border-line bg-white px-3 text-sm text-ink outline-none focus:border-secondary";

export function InfoRows({ rows }) {
  return (
    <dl className="flex flex-col gap-2 text-[12px] leading-[1.5]">
      {rows.map(([label, value]) => (
        <div key={label} className="flex justify-between gap-4">
          <dt className="text-muted">{label}</dt>
          <dd className="text-right font-medium text-ink">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Banner({ tone = "danger", children }) {
  const styles = { danger: "bg-[#FDECEE] text-danger", warning: "bg-warning-soft text-warning", info: "bg-secondary-soft text-secondary", success: "bg-success-soft text-success" };
  return (
    <p className={`flex items-center gap-2 rounded-xl px-3 py-2 text-[12px] font-medium leading-[1.5] ${styles[tone]}`}>
      <Icon name="info" className="size-4" />
      {children}
    </p>
  );
}

// Vertical bars; series = [{label, values:[...]}], colors per value index.
export function Bars({ data, colors = ["#173046", "#C4D8E4"], height = 180, highlight }) {
  const max = Math.max(...data.flatMap((item) => item.values));
  return (
    <div className="flex items-end justify-between gap-2" style={{ height }} role="img" aria-label={data.map((item) => `${item.label} ${item.values.join("/")}`).join(", ")}>
      {data.map((item) => (
        <div key={item.label} className="flex h-full flex-1 flex-col items-center justify-end gap-1.5">
          <div className="flex h-full w-full items-end justify-center gap-1">
            {item.values.map((value, index) => (
              <span
                key={index}
                className="w-full max-w-[14px] rounded-t-[3px]"
                style={{ height: `${(value / max) * 100}%`, backgroundColor: highlight && !highlight(item) ? "#C4D8E4" : colors[index] }}
              />
            ))}
          </div>
          <span className="text-[11px] leading-none text-muted">{item.label}</span>
        </div>
      ))}
    </div>
  );
}

export function Legend({ items }) {
  return (
    <div className="flex flex-wrap items-center gap-3 text-[12px] leading-[1.5] text-muted">
      {items.map(([label, color]) => (
        <span key={label} className="inline-flex items-center gap-1.5">
          <span className="size-2 rounded-full" style={{ backgroundColor: color }} />
          {label}
        </span>
      ))}
    </div>
  );
}

export function Progress({ value, color = "#4280A7", className = "w-[110px]" }) {
  return (
    <span className={`inline-block h-1.5 overflow-hidden rounded-full bg-[#E3ECF2] ${className}`}>
      <span className="block h-full rounded-full" style={{ width: `${Math.max(0, Math.min(100, value))}%`, backgroundColor: color }} />
    </span>
  );
}

// Simple line chart. lines = [{values, color, dashed}], labels = x labels.
export function LineChart({ lines, labels, height = 200, format = (value) => value }) {
  const W = 600;
  const H = height;
  const pad = { top: 10, right: 8, bottom: 24, left: 40 };
  const all = lines.flatMap((line) => line.values);
  const max = Math.max(...all) * 1.1;
  const min = Math.min(0, Math.min(...all));
  const count = lines[0].values.length;
  const x = (index) => pad.left + (index / Math.max(1, count - 1)) * (W - pad.left - pad.right);
  const y = (value) => pad.top + (1 - (value - min) / (max - min)) * (H - pad.top - pad.bottom);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((ratio) => min + (max - min) * ratio);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Trend chart">
      {ticks.map((tick) => (
        <g key={tick}>
          <line x1={pad.left} x2={W - pad.right} y1={y(tick)} y2={y(tick)} stroke="#EEF0F2" />
          <text x={pad.left - 6} y={y(tick) + 4} textAnchor="end" fontSize="11" fill="#6F6F6F">
            {format(tick)}
          </text>
        </g>
      ))}
      {labels.map((label, index) =>
        label ? (
          <text key={index} x={x(index)} y={H - 6} textAnchor="middle" fontSize="11" fill="#6F6F6F">
            {label}
          </text>
        ) : null,
      )}
      {lines.map((line, index) => (
        <path
          key={index}
          d={line.values.map((value, i) => `${i ? "L" : "M"} ${x(i).toFixed(1)} ${y(value).toFixed(1)}`).join(" ")}
          fill="none"
          stroke={line.color}
          strokeWidth="1.8"
          strokeDasharray={line.dashed ? "4 4" : undefined}
          strokeLinejoin="round"
        />
      ))}
    </svg>
  );
}

// Ring chart; rows = [{label, value, color}].
export function Ring({ rows, size = 160, thickness = 26, center }) {
  const total = rows.reduce((sum, row) => sum + row.value, 0);
  const r = (size - thickness) / 2;
  const c = 2 * Math.PI * r;
  let offset = 0;
  return (
    <svg viewBox={`0 0 ${size} ${size}`} className="shrink-0" style={{ width: size, height: size }} role="img" aria-label={rows.map((row) => `${row.label} ${row.value}`).join(", ")}>
      <g transform={`rotate(-90 ${size / 2} ${size / 2})`}>
        {rows.map((row) => {
          const length = (row.value / total) * c;
          const node = <circle key={row.label} cx={size / 2} cy={size / 2} r={r} fill="none" stroke={row.color} strokeWidth={thickness} strokeDasharray={`${Math.max(0, length - 2)} ${c}`} strokeDashoffset={-offset} />;
          offset += length;
          return node;
        })}
      </g>
      {center}
    </svg>
  );
}

// Dashed upload box (front-end only: keeps the chosen file name).
export function UploadBox({ label = "Upload file (optional)", hint = "PNG, JPG up to 5 MB", accept = "image/png,image/jpeg" }) {
  const [file, setFile] = useState("");
  return (
    <label className="flex cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-secondary/60 bg-secondary-soft/40 px-4 py-5 text-center">
      <span className="text-[12px] font-medium leading-[1.5] text-ink">{file || label}</span>
      <span className="text-[11px] leading-[1.5] text-muted">{hint}</span>
      <input type="file" accept={accept} className="sr-only" onChange={(event) => setFile(event.target.files?.[0]?.name ?? "")} />
    </label>
  );
}

// Segmented tabs like Figma's "All | Pending | ..." strip.
export function Tabs({ options, value, onChange, label = "Filter" }) {
  return (
    <div role="tablist" aria-label={label} className="inline-flex flex-wrap items-center gap-1 rounded-full border border-line bg-white p-1">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          role="tab"
          aria-selected={value === option}
          onClick={() => onChange(option)}
          className={`rounded-full px-3 py-1 text-[12px] font-medium leading-[1.5] ${value === option ? "bg-primary text-white" : "text-subtle hover:bg-[#F1F1F1]"}`}
        >
          {option}
        </button>
      ))}
    </div>
  );
}

export const branchDistricts = { "Jeddah 01": "Al Rawdah", "Riyadh 02": "Hittin", "Dammam 01": "Al Faisaliyah", "Riyadh 01": "Al Olaya" };
export const branchFull = (name) => (branchDistricts[name] ? `${name} - ${branchDistricts[name]}` : name);
