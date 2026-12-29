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
  pin: "M12 21s7-6 7-12a7 7 0 0 0-14 0c0 6 7 12 7 12z M12 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",  // Hugeicons stroke-rounded (MIT, @hugeicons/core-free-icons 4.5.0): the KPI icons in the Figma UI Design frames.
  "loader-circle": "M21.9961 12C21.9961 17.5228 17.5189 22 11.9961 22C6.47325 22 1.99609 17.5228 1.99609 12C1.99609 6.47715 6.47325 2 11.9961 2",
  "calendar-03": "M16 2V6M8 2V6 M13 4H11C7.22876 4 5.34315 4 4.17157 5.17157C3 6.34315 3 8.22876 3 12V14C3 17.7712 3 19.6569 4.17157 20.8284C5.34315 22 7.22876 22 11 22H13C16.7712 22 18.6569 22 19.8284 20.8284C21 19.6569 21 17.7712 21 14V12C21 8.22876 21 6.34315 19.8284 5.17157C18.6569 4 16.7712 4 13 4Z M3 10H21 M12.1258 14H12.0008M12.1258 18H12.0008M7.625 14H7.5M7.625 18H7.5M16.625 14H16.5M12.2508 14C12.2508 14.1381 12.1389 14.25 12.0008 14.25C11.8628 14.25 11.7508 14.1381 11.7508 14C11.7508 13.8619 11.8628 13.75 12.0008 13.75C12.1389 13.75 12.2508 13.8619 12.2508 14ZM12.2508 18C12.2508 18.1381 12.1389 18.25 12.0008 18.25C11.8628 18.25 11.7508 18.1381 11.7508 18C11.7508 17.8619 11.8628 17.75 12.0008 17.75C12.1389 17.75 12.2508 17.8619 12.2508 18ZM7.75 14C7.75 14.1381 7.63807 14.25 7.5 14.25C7.36193 14.25 7.25 14.1381 7.25 14C7.25 13.8619 7.36193 13.75 7.5 13.75C7.63807 13.75 7.75 13.8619 7.75 14ZM7.75 18C7.75 18.1381 7.63807 18.25 7.5 18.25C7.36193 18.25 7.25 18.1381 7.25 18C7.25 17.8619 7.36193 17.75 7.5 17.75C7.63807 17.75 7.75 17.8619 7.75 18ZM16.75 14C16.75 14.1381 16.6381 14.25 16.5 14.25C16.3619 14.25 16.25 14.1381 16.25 14C16.25 13.8619 16.3619 13.75 16.5 13.75C16.6381 13.75 16.75 13.8619 16.75 14Z",
  "chart-analysis": "M3 11L5.5 8.5C6.51706 7.48294 7.02558 6.97442 7.63723 6.8616C7.87705 6.81737 8.12295 6.81737 8.36277 6.8616C8.97442 6.97442 9.48295 7.48295 10.5 8.5C11.5171 9.51705 12.0256 10.0256 12.6372 10.1384C12.8771 10.1826 13.1229 10.1826 13.3628 10.1384C13.9744 10.0256 14.4829 9.51705 15.5 8.5L21 3 M3 15V21M9 13V21M15 16V21M21 9V21",
  "alert-circle": "M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0 M12 8V12 M12.125 15.75H12M12.25 15.75C12.25 15.8881 12.1381 16 12 16C11.8619 16 11.75 15.8881 11.75 15.75C11.75 15.6119 11.8619 15.5 12 15.5C12.1381 15.5 12.25 15.6119 12.25 15.75Z",
  "home-03": "M3 11.9896V14.5C3 17.7998 3 19.4497 4.02513 20.4749C5.05025 21.5 6.70017 21.5 10 21.5H14C17.2998 21.5 18.9497 21.5 19.9749 20.4749C21 19.4497 21 17.7998 21 14.5V11.9896C21 10.3083 21 9.46773 20.6441 8.74005C20.2882 8.01237 19.6247 7.49628 18.2976 6.46411L16.2976 4.90855C14.2331 3.30285 13.2009 2.5 12 2.5C10.7991 2.5 9.76689 3.30285 7.70242 4.90855L5.70241 6.46411C4.37533 7.49628 3.71179 8.01237 3.3559 8.74005C3 9.46773 3 10.3083 3 11.9896Z M15 21.5V16.5C15 15.0858 15 14.3787 14.5607 13.9393C14.1213 13.5 13.4142 13.5 12 13.5C10.5858 13.5 9.87868 13.5 9.43934 13.9393C9 14.3787 9 15.0858 9 16.5V21.5",
  "checkmark-circle-01": "M22 12C22 6.47715 17.5228 2 12 2C6.47715 2 2 6.47715 2 12C2 17.5228 6.47715 22 12 22C17.5228 22 22 17.5228 22 12Z M8 12.75C8 12.75 9.6 13.6625 10.4 15C10.4 15 12.8 9.75 16 8",
  "file-dollar": "M11.5001 22C7.72889 22 5.84327 22 4.67169 20.8284C3.50012 19.6568 3.50012 17.7712 3.50012 14V10.6568C3.50012 9.83934 3.50012 9.43059 3.65236 9.06305C3.8046 8.6955 4.09363 8.40647 4.67169 7.82841L9.40824 3.09187C9.90713 2.59298 10.1566 2.34354 10.4656 2.19573C10.5299 2.16499 10.5958 2.1377 10.6629 2.11399C10.986 1.99998 11.3387 1.99998 12.0443 1.99998C15.2893 1.99998 16.9118 1.99998 18.0108 2.88606C18.2328 3.06506 18.435 3.2673 18.614 3.48931C19.4085 4.47465 19.4906 5.88084 19.4991 8.49998M10.5001 2.49998V2.99998V2.99999C10.5001 5.82841 10.5001 7.24263 9.62144 8.1213C8.74276 8.99998 7.32855 8.99998 4.50012 8.99998H4.00012 M18.0001 20.5H18.7501C19.7166 20.5 20.5001 19.7165 20.5001 18.75C20.5001 17.7835 19.7166 17 18.7501 17H17.2501C16.2836 17 15.5001 16.2165 15.5001 15.25C15.5001 14.2835 16.2836 13.5 17.2501 13.5H18.0001M18.0001 20.5H15.5001M18.0001 20.5V22M20.5001 13.5H18.0001M18.0001 13.5V12",
  "layers-01": "M8.64298 3.14559L6.93816 3.93362C4.31272 5.14719 3 5.75397 3 6.75C3 7.74603 4.31272 8.35281 6.93817 9.56638L8.64298 10.3544C10.2952 11.1181 11.1214 11.5 12 11.5C12.8786 11.5 13.7048 11.1181 15.357 10.3544L17.0618 9.56638C19.6873 8.35281 21 7.74603 21 6.75C21 5.75397 19.6873 5.14719 17.0618 3.93362L15.357 3.14559C13.7048 2.38186 12.8786 2 12 2C11.1214 2 10.2952 2.38186 8.64298 3.14559Z M20.788 11.0972C20.9293 11.2959 21 11.5031 21 11.7309C21 12.7127 19.6873 13.3109 17.0618 14.5072L15.357 15.284C13.7048 16.0368 12.8786 16.4133 12 16.4133C11.1214 16.4133 10.2952 16.0368 8.64298 15.284L6.93817 14.5072C4.31272 13.3109 3 12.7127 3 11.7309C3 11.5031 3.07067 11.2959 3.212 11.0972 M20.3767 16.2661C20.7922 16.5971 21 16.927 21 17.3176C21 18.2995 19.6873 18.8976 17.0618 20.0939L15.357 20.8707C13.7048 21.6236 12.8786 22 12 22C11.1214 22 10.2952 21.6236 8.64298 20.8707L6.93817 20.0939C4.31272 18.8976 3 18.2995 3 17.3176C3 16.927 3.20778 16.5971 3.62334 16.2661",
  "estimate-01": "M4 8H20 M12 11.875V12M8 11.875V12M12.25 12C12.25 11.8619 12.1381 11.75 12 11.75C11.8619 11.75 11.75 11.8619 11.75 12C11.75 12.1381 11.8619 12.25 12 12.25C12.1381 12.25 12.25 12.1381 12.25 12ZM8.25 12C8.25 11.8619 8.13807 11.75 8 11.75C7.86193 11.75 7.75 11.8619 7.75 12C7.75 12.1381 7.86193 12.25 8 12.25C8.13807 12.25 8.25 12.1381 8.25 12Z M12 15.875V16M8 15.875V16M12.25 16C12.25 15.8619 12.1381 15.75 12 15.75C11.8619 15.75 11.75 15.8619 11.75 16C11.75 16.1381 11.8619 16.25 12 16.25C12.1381 16.25 12.25 16.1381 12.25 16ZM8.25 16C8.25 15.8619 8.13807 15.75 8 15.75C7.86193 15.75 7.75 15.8619 7.75 16C7.75 16.1381 7.86193 16.25 8 16.25C8.13807 16.25 8.25 16.1381 8.25 16Z M20 10V8C20 5.17157 20 3.75736 19.1213 2.87868C18.2426 2 16.8284 2 14 2H10C7.17157 2 5.75736 2 4.87868 2.87868C4 3.75736 4 5.17157 4 8V14C4 16.8284 4 18.2426 4.87868 19.1213C5.75736 20 7.17157 20 10 20H12 M18 20.5H18.5C19.3284 20.5 20 19.8284 20 19C20 18.1716 19.3284 17.5 18.5 17.5H17.5C16.6716 17.5 16 16.8284 16 16C16 15.1716 16.6716 14.5 17.5 14.5H18M18 20.5H16M18 20.5V22M20 14.5H18M18 14.5V13",
  "lightbulb": "M18.9961 9C18.9961 10.9476 18.2007 12.7095 16.917 13.9785C16.5411 14.35 16.3532 14.5357 16.3363 14.553C15.6101 15.2943 15.4889 15.5876 15.4796 16.6252C15.4793 16.6494 15.48 16.7344 15.4812 16.9043C15.4817 16.9799 15.482 17.0176 15.4812 17.0495C15.4549 18.1098 14.6056 18.9652 13.5456 18.999C13.5137 19 13.4759 19 13.4004 19H10.6207C10.5309 19 10.486 19 10.4481 18.9986C9.40314 18.9589 8.56516 18.1209 8.52547 17.0759C8.52402 17.038 8.52402 16.9931 8.52402 16.9033C8.52402 16.7241 8.52402 16.6345 8.52348 16.6059C8.50393 15.5845 8.38589 15.3019 7.67314 14.5701C7.65312 14.5495 7.46075 14.3594 7.07601 13.9792C5.79184 12.7102 4.99609 10.948 4.99609 9C4.99609 5.13401 8.1301 2 11.9961 2C15.8621 2 18.9961 5.13401 18.9961 9Z M9.99609 19V20C9.99609 21.1046 10.8915 22 11.9961 22C13.1007 22 13.9961 21.1046 13.9961 20V19 M8.49609 16H15.4961",
};

export function Icon({ name, className = "size-[18px]", stroke = 1.6 }) {
  return (
    <svg viewBox="0 0 24 24" className={`shrink-0 ${className}`} fill="none" stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={paths[name] ?? paths.info} />
    </svg>
  );
}

export function money(value) {
  return Math.round(value).toLocaleString("en-US");
}

// flat: no background or rounded corners, for cards grouped inside one white block (Figma).
export function Card({ title, subtitle, action, children, className = "", bodyClassName = "", flat = false }) {
  return (
    <article className={`flex min-w-0 flex-col gap-4 p-6 ${flat ? "" : "rounded-[20px] bg-white/80"} ${className}`}>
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
// Figma KPI card: 154px tall (20 + 36 icon + 12 + 36 value + 12 + 18 note + 20).
// small: the compact KPIs of POS vs ERP Reconciliation, which Figma groups in one white
// strip (no card of their own, 18px padding, 12px label, 16px value, 32px icon box).
export function KpiCard({ label, value, unit, prefix, icon, note, tone = "muted", small = false, children }) {
  return (
    <article className={`flex min-w-0 flex-col ${small ? "gap-2.5 p-[18px]" : "gap-3 rounded-[20px] bg-white/80 p-5"}`}>
      <div className="flex items-center justify-between gap-3">
        <p className={`${small ? "text-[12px]" : "text-sm"} font-medium leading-[1.5] text-ink`}>{label}</p>
        {icon && (
          <span className={`flex shrink-0 items-center justify-center bg-[#ECF2F6] text-ink ${small ? "size-8 rounded-[10px]" : "size-9 rounded-xl"}`}>
            <Icon name={icon} className={small ? "size-[18px]" : "size-6"} stroke={1.5} />
          </span>
        )}
      </div>
      <p className={`${small ? "text-[16px] leading-[1.5]" : "text-[24px] leading-[1.5]"} font-semibold text-ink`}>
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
  return <span className={`inline-flex items-center whitespace-nowrap rounded-full px-2.5 py-1 text-[12px] font-medium leading-[1.5] ${pillTone[tone]} ${className}`}>{children}</span>;
}

export const th = "px-3 py-2.5 text-left text-[12px] font-medium leading-[1.5] text-muted whitespace-nowrap";
// No text colour here: cells inherit ink from the body, so a tone class such as
// text-danger on a cell is not overridden (in Tailwind v4 text-ink would win over it).
export const td = "h-[55px] px-3 py-2 text-[12px] leading-[1.5]";
// Figma uses 14px body text in the Peak Hours and Price Adjustment tables.
export const tdLg = td.replace("text-[12px]", "text-[14px]");
export const tr = "border-b border-line/70 last:border-0";

// compact: 4px cell padding; widths: column widths (px or %) as drawn in Figma.
export function Table({ head, children, minWidth = 640, compact = false, widths }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse" style={{ minWidth }}>
        {widths && (
          <colgroup>
            {widths.map((width, index) => (
              <col key={index} style={{ width }} />
            ))}
          </colgroup>
        )}
        <thead>
          <tr className="border-b border-line">
            {head.map((label, index) => (
              <th key={`${label}-${index}`} className={compact ? th.replace("px-3", "px-1") : th}>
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
    // Figma "button 40 medium" (Cancel in dialogs): white with a navy border.
    secondary: "border border-primary bg-white text-primary hover:bg-[#F8F6F6]",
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
  // BOM so Excel opens Arabic names as UTF-8.
  const url = URL.createObjectURL(new Blob([`\uFEFF${text}`], { type: "text/csv" }));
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

// Modal and drawer in the Figma style: no divider lines, 24px padding and one even gap
// between the title, the content and the buttons (16px in most Figma modals, 18 or 20 in a few).
function DialogHead({ title, subtitle, header, onClose }) {
  return (
    <div className="flex items-start justify-between gap-3 px-6 pt-6">
      {header ?? (
        <div>
          <h2 className="text-base font-semibold leading-[1.5] text-ink">{title}</h2>
          {subtitle && <p className="text-[12px] leading-[1.5] text-muted">{subtitle}</p>}
        </div>
      )}
      <button type="button" onClick={onClose} aria-label="Close" className="shrink-0 rounded-lg text-ink hover:bg-[#F1F1F1]">
        <Icon name="close" className="size-6" />
      </button>
    </div>
  );
}

export function Modal({ title, subtitle, onClose, children, footer, width = 520, gap = 16 }) {
  useEscape(onClose);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <button type="button" aria-label="Close" onClick={onClose} className="absolute inset-0 bg-[#3C4A5A]/40" />
      <div role="dialog" aria-modal="true" aria-label={title} className="relative flex max-h-[90vh] w-full flex-col overflow-hidden rounded-[20px] border border-line bg-white shadow-[0_16px_40px_rgba(38,38,38,0.16)]" style={{ maxWidth: width }}>
        <DialogHead title={title} onClose={onClose} />
        <div className="flex-1 overflow-y-auto px-6" style={{ paddingTop: gap, paddingBottom: footer ? gap : 24 }}>
          {/* Figma puts the subtitle on its own row, one gap below the title. */}
          {subtitle && <p className="text-[12px] leading-[1.5] text-muted" style={{ marginBottom: gap }}>{subtitle}</p>}
          {children}
        </div>
        {footer && <div className="flex items-center justify-end gap-3 px-6 pb-6">{footer}</div>}
      </div>
    </div>
  );
}

// Full height like the Figma Item Performance drawer; buttons stay pinned at the bottom
// (as in the in-page Figma drawer) so long content never hides them.
export function Drawer({ title, header, onClose, children, footer, width = 560 }) {
  useEscape(onClose);
  return (
    <div className="fixed inset-0 z-50 flex justify-end">
      <button type="button" aria-label="Close" onClick={onClose} className="absolute inset-0 bg-[#3C4A5A]/40" />
      <aside role="dialog" aria-modal="true" aria-label={title} className="relative flex h-full w-full flex-col bg-white shadow-[-8px_0_24px_rgba(38,38,38,0.08)]" style={{ maxWidth: width }}>
        <DialogHead title={title} header={header} onClose={onClose} />
        <div className={`flex-1 overflow-y-auto px-6 pt-[18px] ${footer ? "pb-[18px]" : "pb-6"}`}>{children}</div>
        {footer && <div className="flex justify-end gap-3 px-6 pb-6">{footer}</div>}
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

export const inputClass = "h-10 w-full rounded-xl border border-line bg-white px-3 text-sm text-ink outline-none focus:border-secondary";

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
// names (optional) labels each value, shown on hover, for charts without a legend.
export function Bars({ data, colors = ["#173046", "#C4D8E4"], height = 180, highlight, names }) {
  const max = Math.max(...data.flatMap((item) => item.values));
  const describe = (values) => (names ? values.map((value, index) => `${names[index]} ${value}`).join(", ") : values.join("/"));
  return (
    <div className="flex items-end justify-between gap-2" style={{ height }} role="img" aria-label={data.map((item) => `${item.label} ${describe(item.values)}`).join("; ")}>
      {data.map((item) => (
        <div key={item.label} className="flex h-full min-w-0 flex-1 flex-col items-center justify-end gap-1.5">
          <div className="flex h-full w-full items-end justify-center gap-1">
            {item.values.map((value, index) => (
              <span
                key={index}
                title={names ? `${item.label} · ${names[index]}: ${value}` : undefined}
                className="w-full max-w-[14px] rounded-t-[3px]"
                style={{ height: `${(value / max) * 100}%`, backgroundColor: highlight && !highlight(item) ? "#C4D8E4" : colors[index] }}
              />
            ))}
          </div>
          <span title={item.label} className="-mb-0.5 max-w-full truncate pb-0.5 text-[11px] leading-none text-muted">{item.label}</span>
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

// Width of an element, so charts draw in real pixels (dots stay round, dashes even).
export function useWidth(fallback = 600) {
  const [node, setNode] = useState(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    if (!node) return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(1, Math.round(entry.contentRect.width))));
    observer.observe(node);
    return () => observer.disconnect();
  }, [node]);
  return [setNode, width];
}

// Smooth curve through the points that never overshoots them (monotone cubic).
export function smoothPath(points) {
  const n = points.length;
  const f = (value) => value.toFixed(1);
  if (n < 3) return points.map(([px, py], index) => `${index ? "L" : "M"}${f(px)},${f(py)}`).join(" ");
  const dx = [];
  const slope = [];
  for (let i = 0; i < n - 1; i += 1) {
    dx[i] = points[i + 1][0] - points[i][0];
    slope[i] = (points[i + 1][1] - points[i][1]) / dx[i];
  }
  const tangent = [slope[0]];
  for (let i = 1; i < n - 1; i += 1) {
    tangent[i] = slope[i - 1] * slope[i] <= 0 ? 0 : (3 * (dx[i - 1] + dx[i])) / ((2 * dx[i] + dx[i - 1]) / slope[i - 1] + (dx[i] + 2 * dx[i - 1]) / slope[i]);
  }
  tangent[n - 1] = slope[n - 2];
  let d = `M${f(points[0][0])},${f(points[0][1])}`;
  for (let i = 0; i < n - 1; i += 1) {
    const [x0, y0] = points[i];
    const [x1, y1] = points[i + 1];
    const h = dx[i] / 3;
    d += ` C${f(x0 + h)},${f(y0 + tangent[i] * h)} ${f(x1 - h)},${f(y1 - tangent[i + 1] * h)} ${f(x1)},${f(y1)}`;
  }
  return d;
}

// Line chart in the Figma style: thick line, no axes, dashed guide lines.
// lines = [{values, color, dashed}]; labels name the points for screen readers.
// grid = guide line positions as a share of the height. A single solid line gets
// dots on its first, middle and last point and sits in the middle band of the chart.
export function LineChart({ lines, labels = [], height = 200, format = (value) => value, grid = [0.2, 0.5, 0.8] }) {
  const [ref, W] = useWidth();
  const H = height;
  const inset = 12;
  const all = lines.flatMap((line) => line.values);
  const min = Math.min(...all);
  const max = Math.max(...all);
  const solid = lines.filter((line) => !line.dashed);
  const [top, bottom] = solid.length > 1 ? [0.15, 0.81] : [0.34, 0.74];
  const count = lines[0].values.length;
  const x = (index) => inset + (index / Math.max(1, count - 1)) * (W - inset * 2);
  const y = (value) => H * (bottom - ((value - min) / (max - min || 1)) * (bottom - top));
  const dots = solid.length === 1 ? [0, Math.floor(count / 2), count - 1] : [];
  const summary = solid.map((line) => line.values.map((value, index) => `${labels[index] || index + 1}: ${format(value)}`).join(", ")).join("; ");
  return (
    <div ref={ref} className="w-full">
      <svg width="100%" height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`Trend chart. ${summary}`}>
        {grid.map((share) => (
          <line key={share} x1={0} x2={W} y1={Math.round(H * share) + 0.5} y2={Math.round(H * share) + 0.5} stroke="#EFEEEE" strokeDasharray="4 4" />
        ))}
        {lines.map((line, index) => (
          <path
            key={index}
            d={line.values.map((value, i) => `${i ? "L" : "M"} ${x(i).toFixed(1)} ${y(value).toFixed(1)}`).join(" ")}
            fill="none"
            stroke={line.color}
            strokeWidth={line.dashed ? 1.5 : 2.5}
            strokeDasharray={line.dashed ? "4 4" : undefined}
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ))}
        {dots.map((index) => (
          <circle key={index} cx={x(index)} cy={y(solid[0].values[index])} r={4} fill={solid[0].color} />
        ))}
      </svg>
    </div>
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
// Figma: #ECF2F6 fill, dashed #4280A7 border, 12px text; 78px tall with a hint line.
export function UploadBox({ label = "Upload file (optional)", hint = "PNG, JPG up to 5 MB", accept = "image/png,image/jpeg", className = "" }) {
  const [file, setFile] = useState("");
  return (
    <label className={`flex cursor-pointer flex-col items-center justify-center gap-1 rounded-xl border border-dashed border-secondary bg-[#ECF2F6] px-4 py-[18px] text-center ${className}`}>
      <span className="text-[12px] font-medium leading-[1.5] text-primary">{file || label}</span>
      {hint && <span className="text-[12px] leading-[1.5] text-muted">{hint}</span>}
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
// Only the mock branches have a district: the API has no such field.
export const branchFull = (name) => (__DEMO_WITHOUT_API__ && branchDistricts[name] ? `${name} - ${branchDistricts[name]}` : name);
