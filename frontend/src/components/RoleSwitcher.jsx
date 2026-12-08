import { useEffect, useRef, useState } from "react";
import { ownerRole, roles } from "../auth/roles";

// Demo-only: lets you view the dashboard as any role until real login exists.
const options = [...roles, ownerRole];

function initials(label) {
  return label
    .split(/[\s/&]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => word[0].toUpperCase())
    .join("");
}

export default function RoleSwitcher({ role, onChange }) {
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const current = options.find((item) => item.id === role) ?? options[0];

  useEffect(() => {
    function onPointerDown(event) {
      if (!ref.current?.contains(event.target)) setOpen(false);
    }
    window.addEventListener("pointerdown", onPointerDown);
    return () => window.removeEventListener("pointerdown", onPointerDown);
  }, []);

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
        aria-label={`Viewing as ${current.label}. Switch role`}
        title={`Viewing as ${current.label}`}
        className="inline-flex h-10 items-center gap-2 rounded-xl bg-[#E3ECF2] px-2 text-[12px] font-medium leading-[1.5] text-primary"
      >
        <span className="grid size-7 place-items-center rounded-lg bg-white">{initials(current.label)}</span>
        <span className="max-w-[140px] truncate max-md:hidden">{current.label}</span>
        <img src="/figma/chevron.svg" alt="" className={`size-[18px] max-w-none transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <div className="absolute right-0 top-[52px] z-30 w-[240px] rounded-xl bg-white py-2 shadow-[0_8px_24px_rgba(38,38,38,0.12)]">
          <p className="px-4 pb-1 pt-1 text-[11px] font-medium uppercase tracking-wide text-muted">View as</p>
          {options.map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onChange(item.id);
                setOpen(false);
              }}
              className={`flex w-full items-center justify-between px-4 py-2.5 text-left text-sm leading-[1.5] hover:bg-[#F6F6F6] ${
                item.id === role ? "font-semibold text-primary" : "text-[#4E505A]"
              } ${item.id === ownerRole.id ? "mt-1 border-t border-line" : ""}`}
            >
              {item.label}
              {item.id === role && <span aria-hidden="true">✓</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
