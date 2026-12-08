import { useEffect, useRef, useState } from "react";
import Menu from "./Menu";
import { useAccess } from "../auth/AccessContext";
import { features, pages } from "../auth/pages";
import { roles } from "../auth/roles";

function Toggle({ on, onChange, label }) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      aria-label={label}
      onClick={onChange}
      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${on ? "bg-primary" : "bg-[#D9D6D6]"}`}
    >
      <span className={`absolute top-0.5 size-5 rounded-full bg-white shadow transition-[left] ${on ? "left-[22px]" : "left-0.5"}`} />
    </button>
  );
}

function PageRow({ page, on, onToggle }) {
  return (
    <li className="flex items-center justify-between gap-4 border-b border-line py-3 last:border-0">
      <span className="flex min-w-0 items-center gap-3">
        <span
          aria-hidden="true"
          className={`size-5 shrink-0 ${on ? "bg-primary" : "bg-[#B5B3B3]"}`}
          style={{ WebkitMask: `url(${page.icon}) center / contain no-repeat`, mask: `url(${page.icon}) center / contain no-repeat` }}
        />
        <span className={`truncate text-sm font-medium ${on ? "text-ink" : "text-muted"}`}>{page.title ?? page.label}</span>
      </span>
      <Toggle on={on} onChange={onToggle} label={`${page.label} ${on ? "on" : "off"}`} />
    </li>
  );
}

export default function AdminPermissionsView() {
  const { access, togglePage, setRolePages, resetRole } = useAccess();
  const [roleId, setRoleId] = useState(roles[0].id);
  const [menuOpen, setMenuOpen] = useState(false);
  const menuRef = useRef(null);
  const role = roles.find((item) => item.id === roleId);
  const enabled = access[roleId] ?? [];
  const total = pages.length + features.length;

  useEffect(() => {
    function onPointerDown(event) {
      if (!menuRef.current?.contains(event.target)) setMenuOpen(false);
    }
    window.addEventListener("pointerdown", onPointerDown);
    return () => window.removeEventListener("pointerdown", onPointerDown);
  }, []);

  const section = (title, list) => (
    <article className="rounded-[20px] bg-white/80 p-6">
      <h2 className="mb-2 text-sm font-semibold leading-[1.5]">{title}</h2>
      <ul>
        {list.map((page) => (
          <PageRow key={page.id} page={page} on={enabled.includes(page.id)} onToggle={() => togglePage(roleId, page.id)} />
        ))}
      </ul>
    </article>
  );

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-4">
        <div ref={menuRef}>
          <Menu
            open={menuOpen}
            label={role.label}
            onToggle={() => setMenuOpen((value) => !value)}
            options={roles.map((item) => item.label)}
            onSelect={(label) => {
              setRoleId(roles.find((item) => item.label === label).id);
              setMenuOpen(false);
            }}
          />
        </div>
        <p className="text-sm text-muted">
          {enabled.length} of {total} on
        </p>
        <div className="ml-auto flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setRolePages(roleId, [...pages, ...features].map((page) => page.id))}
            className="h-11 rounded-xl border border-[#E2DFDF] bg-[#F8F6F6] px-3 text-sm font-medium text-[#4E505A] hover:bg-white"
          >
            All on
          </button>
          <button
            type="button"
            onClick={() => setRolePages(roleId, [])}
            className="h-11 rounded-xl border border-[#E2DFDF] bg-[#F8F6F6] px-3 text-sm font-medium text-[#4E505A] hover:bg-white"
          >
            All off
          </button>
          <button
            type="button"
            onClick={() => resetRole(roleId)}
            className="h-11 rounded-xl border border-primary bg-[#F8F6F6] px-3 text-sm font-medium text-primary"
          >
            Reset to default
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[minmax(0,2fr)_minmax(280px,1fr)]">
        {section("Pages", pages)}
        {section("Features", features)}
      </div>
    </div>
  );
}
