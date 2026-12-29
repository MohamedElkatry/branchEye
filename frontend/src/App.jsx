import { useEffect, useMemo, useRef, useState } from "react";
import { ColumnSizer, ResizableTh, columnTableWidth, useResizableColumns } from "./components/columnResize";
import Icon from "./components/Icon";
import AlertsView from "./components/AlertsView";
import BudgetsView from "./components/BudgetsView";
import BranchesLiveView from "./components/BranchesLiveView";
import BranchesView from "./components/BranchesView";
import CompanyView from "./components/CompanyView";
import PeakHoursView from "./components/PeakHoursView";
import MenuEngineeringView from "./components/MenuEngineeringView";
import InsightsView from "./components/InsightsView";
import InventoryView from "./components/InventoryView";
import WasteView from "./components/WasteView";
import PurchaseRequestsView from "./components/PurchaseRequestsView";
import PurchaseOrdersView from "./components/PurchaseOrdersView";
import SuppliersView from "./components/SuppliersView";
import CostCentersView from "./components/CostCentersView";
import ReconciliationView from "./components/ReconciliationView";
import EmptyPage from "./components/EmptyPage";
import ForecastView from "./components/ForecastView";
import FinancialsView from "./components/FinancialsView";
import Menu from "./components/Menu";
import PerformanceView from "./components/PerformanceView";
import ProductsView from "./components/ProductsView";
import ReportsView from "./components/ReportsView";
import SalesView from "./components/SalesView";
import SettingsView from "./components/SettingsView";
import UsersView from "./components/UsersView";
import { Icon as KitIcon, downloadCsv } from "./components/kit";
import { navIcons } from "./auth/navIcons";
import { pages, sections } from "./auth/pages";
import { useBranches } from "./branches";
import {
  alerts as mockAlerts,
  branches as mockBranches,
  formatNumber,
  formatSigned,
  kpis,
  periods,
  withShares,
} from "./dashboardData";

// Open alerts shown in the bell popover (mock until the alerts API exists).
const openAlerts = [
  { id: "pos-dammam", title: "POS sync delayed · Dammam 01", body: "No POS sales received for 3 hours", level: "Critical", time: "15m ago" },
  { id: "waste-riyadh", title: "Food waste above threshold · Riyadh 01", body: "8.4% actual vs 5.0% approved threshold", level: "Critical", time: "1h ago" },
  { id: "stock-bun", title: "Brioche Burger Bun out of stock · Riyadh 01", body: "Below minimum · purchase request suggested", level: "Warning", time: "2h ago" },
];

const alertTabs = [
  { id: "All", label: "All" },
  { id: "Critical", label: "Critical" },
  { id: "Weekly Alerts", label: "Weekly Alrets" },
];

function NavIcon({ id, icon }) {
  // Pages that aren't in the Figma sidebar yet use a kit icon.
  if (icon) return <KitIcon name={icon} className="size-5" stroke={1.5} />;
  return (
    <svg viewBox={`26 ${navIcons[id].y} 20 20`} className="size-5 shrink-0 overflow-visible" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
      {navIcons[id].paths.map(([d, flags]) => (
        <path key={d} d={d} strokeLinecap={flags.includes("c") ? "round" : "butt"} strokeLinejoin={flags.includes("j") ? "round" : "miter"} />
      ))}
    </svg>
  );
}

const branchBars = {
  42: { width: 96, color: "#4280A7" },
  30: { width: 80, color: "rgba(66,128,167,0.9)" },
  18: { width: 55, color: "rgba(66,128,167,0.8)" },
  10: { width: 40, color: "rgba(66,128,167,0.7)" },
};

function statusClass(status) {
  if (status === "Optimal") return "bg-[#E3F7E4] text-[#359839]";
  if (status === "Stable") return "bg-[#E3ECF2] text-[#4280A7]";
  return "bg-[#FFF5E6] text-[#BF7200]";
}

function Delta({ positive, children }) {
  const text = String(children);
  const space = text.indexOf(" ");
  const value = space === -1 ? text : text.slice(0, space);
  const rest = space === -1 ? "" : text.slice(space + 1);
  return (
    <span className="inline-flex items-center gap-2 text-[12px] font-normal leading-[1.5] text-ink">
      <span>
        <span className={positive ? "text-[#359839]" : "text-danger"}>{value}</span>
        {rest ? ` ${rest}` : ""}
      </span>
      <img src={positive ? "/figma/arrow-rise.svg" : "/figma/arrow-fall.svg"} alt="" className="size-4 max-w-none" />
    </span>
  );
}

function useMediaQuery(query) {
  const [matches, setMatches] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const list = window.matchMedia(query);
    const onChange = () => setMatches(list.matches);
    onChange();
    list.addEventListener("change", onChange);
    return () => list.removeEventListener("change", onChange);
  }, [query]);
  return matches;
}

// Pages that share the same props; the rest are wired one by one below.
const pageViews = {
  "peak-hours": PeakHoursView,
  branches: BranchesView,
  menu: MenuEngineeringView,
  insights: InsightsView,
  inventory: InventoryView,
  waste: WasteView,
  "purchase-requests": PurchaseRequestsView,
  "purchase-orders": PurchaseOrdersView,
  suppliers: SuppliersView,
  "cost-centers": CostCentersView,
  reconciliation: ReconciliationView,
};

// "Mohammed Al-Qahtani" → "MA"
function initials(name) {
  const words = name.trim().split(/\s+/);
  return [words[0], words.length > 1 ? words.at(-1) : ""].map((word) => word.charAt(0).toUpperCase()).join("");
}

export default function App({ user, onUserChange, onLogout }) {
  const isDesktop = useMediaQuery("(min-width: 1024px)");
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [selectedNav, setActiveNav] = useState("overview");
  const [period, setPeriod] = useState(periods[0]);
  const { names, figures, records } = useBranches();
  const branches = useMemo(() => withShares(figures(mockBranches)), [figures]);
  const [chosenBranch, setBranch] = useState("All branches");
  // A branch that was renamed since it was chosen isn't in the list any more.
  const branch = names.includes(chosenBranch) ? chosenBranch : "All branches";
  const [search, setSearch] = useState("");
  const [alertTab, setAlertTab] = useState("All");
  const [openMenu, setOpenMenu] = useState(null);
  const [aiOpen, setAiOpen] = useState(false);
  const [collapsedPreference, setSidebarCollapsed] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [notesOpen, setNotesOpen] = useState(false);
  const [alertsRead, setAlertsRead] = useState(false);
  const bellAlerts = alertsRead ? [] : records(openAlerts);
  const menusRef = useRef(null);
  const notesRef = useRef(null);
  const summaryColumns = useResizableColumns(5);

  useEffect(() => {
    function onPointerDown(event) {
      if (!menusRef.current?.contains(event.target)) setOpenMenu(null);
      if (!notesRef.current?.contains(event.target)) setNotesOpen(false);
    }
    window.addEventListener("pointerdown", onPointerDown);
    return () => window.removeEventListener("pointerdown", onPointerDown);
  }, []);

  useEffect(() => {
    if (isDesktop) setMobileNavOpen(false);
  }, [isDesktop]);

  useEffect(() => {
    if (!mobileNavOpen) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape") setMobileNavOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileNavOpen]);

  const sidebarCollapsed = collapsedPreference && isDesktop;

  // Like the Figma sidebar: every page, grouped in its three sections.
  const activeNav = selectedNav;
  const current = pages.find((item) => item.id === activeNav);
  const canManage = Boolean(user.permissions?.includes("company.manage"));
  const visiblePages = pages.filter((item) => !item.permission || user.permissions?.includes(item.permission));
  const visibleSections = sections.filter((section) => visiblePages.some((item) => item.section === section));

  useEffect(() => {
    document.title = activeNav === "performance" ? "Branches Performance" : "BranchEye";
  }, [activeNav]);

  const visibleBranches = useMemo(() => {
    return branches.filter((item) => {
      const matchesBranch = branch === "All branches" || item.name === branch;
      const query = search.trim().toLowerCase();
      const matchesSearch = !query || item.name.toLowerCase().includes(query);
      return matchesBranch && matchesSearch;
    });
  }, [branches, branch, search]);

  const visibleAlerts = useMemo(() => {
    return records(mockAlerts).filter((item) => {
      const matchesTab = alertTab === "All" || item.tab === alertTab;
      const matchesBranch = branch === "All branches" || item.branch === null || item.branch === branch;
      return matchesTab && matchesBranch;
    });
  }, [records, alertTab, branch]);

  const selectedBranch = branches.find((item) => item.name === branch);
  const total = (field) => branches.reduce((sum, item) => sum + item[field], 0);
  const target = branches.reduce((sum, item) => sum + item.sales / (item.budget / 100), 0);
  const achieved = target ? Math.round((total("sales") / target) * 100) : 0;
  // Adds up the branches in the table, so the cards match it. The changes since last year stay mock.
  const networkValues = {
    "Total Sales": `SAR ${formatNumber(total("sales"))}`,
    "Total Orders": formatNumber(total("orders")),
    "Operating Contribution": `${total("contribution") < 0 ? "-" : ""}SAR ${formatNumber(total("contribution"))}`,
    "Operating Margin %": `${total("sales") ? ((total("contribution") / total("sales")) * 100).toFixed(1) : "0.0"}%`,
    "Budget Achievement %": `${achieved}%`,
  };
  const networkDeltas = target ? { "Budget Achievement %": { delta: `${formatSigned(achieved - 100)}% vs target`, positive: achieved >= 100 } } : {};
  const cards = selectedBranch
    ? [
        {
          label: "Total Sales",
          value: `SAR ${formatNumber(selectedBranch.sales)}`,
          delta: `${formatSigned(selectedBranch.budgetVar)}% vs budget`,
          positive: selectedBranch.budgetVar >= 0,
        },
        {
          label: "Total Orders",
          value: formatNumber(selectedBranch.orders),
          delta: period,
          positive: true,
        },
        {
          label: "Operating Contribution",
          value: `${selectedBranch.contribution < 0 ? "-" : ""}SAR ${formatNumber(selectedBranch.contribution)}`,
          delta: `Margin ${formatSigned(selectedBranch.margin)}%`,
          positive: selectedBranch.contribution >= 0,
        },
        {
          label: "Operating Margin %",
          value: `${selectedBranch.margin.toFixed(1)}%`,
          delta: `${formatSigned(selectedBranch.margin)} pts`,
          positive: selectedBranch.margin >= 0,
        },
        {
          label: "Budget Achievement %",
          value: `${selectedBranch.budget}%`,
          delta: `${formatSigned(selectedBranch.budgetVar)}% vs target`,
          positive: selectedBranch.budget >= 100,
        },
      ]
    : __DEMO_WITHOUT_API__
      ? kpis
      : kpis.map((card) => ({ ...card, value: networkValues[card.label], ...networkDeltas[card.label] }));

  const revenue = selectedBranch ? selectedBranch.sales : total("sales");

  const pageTitle = settingsOpen ? "Settings" : current ? current.title ?? current.label : "BranchEye";

  function openPerformance(name) {
    setBranch(name);
    setActiveNav("performance");
  }

  function downloadOverview() {
    const header = ["Branch", "Sales", "Orders", "Budget %", "Contribution", "Margin", "Status"];
    const branchLines = visibleBranches.map((item) => [item.name, item.sales, item.orders, item.budget, item.contribution, item.margin, item.status]);
    downloadCsv("overview-report.csv", [["Metric", "Value"], ...cards.map((card) => [card.label, card.value]), [], header, ...branchLines]);
  }

  return (
    <div className="flex min-h-screen bg-[#F8F6F6] text-ink">
      {mobileNavOpen && <div className="fixed inset-0 z-40 bg-[rgba(6,6,6,0.4)] lg:hidden" onClick={() => setMobileNavOpen(false)} />}
      <aside className={`sticky top-0 flex h-screen shrink-0 flex-col justify-between border-r-[0.5px] max-lg:overflow-y-auto border-[#E2DFDF] bg-white shadow-[2px_0_6px_rgba(184,153,235,0.05)] max-lg:fixed max-lg:inset-y-0 max-lg:left-0 max-lg:z-50 max-lg:transition-transform ${mobileNavOpen ? "" : "max-lg:-translate-x-full"} ${sidebarCollapsed ? "w-[72px]" : "w-[218px]"}`}>
        <div className="flex min-h-0 flex-1 flex-col gap-4">
          <div className={`flex h-16 items-center gap-2 py-5 ${sidebarCollapsed ? "justify-center px-3" : "pl-[22px] pr-[18px]"}`}>
            <img src="/figma/logo.png" alt="" className="size-8 shrink-0 rounded-full object-cover" />
            {!sidebarCollapsed && (
              <p className="w-[118px] text-[22px] font-semibold leading-[1.5]">
                <span className="text-primary"> Branch</span>
                <span className="text-secondary">Eye</span>
              </p>
            )}
          </div>
          <nav className={`flex min-h-0 flex-col gap-1.5 overflow-y-auto px-3 pb-2 ${sidebarCollapsed ? "items-center" : "w-full"}`}>
            {visibleSections.map((section, index) => (
              <div key={section} className={`flex flex-col gap-0.5 ${sidebarCollapsed ? "items-center" : ""}`}>
                {sidebarCollapsed ? (
                  index > 0 && <span aria-hidden="true" className="my-1 h-px w-8 bg-line" />
                ) : (
                  <p className="px-3 pt-1 text-[12px] font-medium leading-[1.5] text-muted">{section}</p>
                )}
                {visiblePages.filter((item) => item.section === section).map((item) => {
              const active = item.id === activeNav && !settingsOpen;
              return (
                <button
                  key={item.id}
                  type="button"
                  title={item.label}
                  onClick={() => {
                    setSettingsOpen(false);
                    setMobileNavOpen(false);
                    setActiveNav(item.id);
                  }}
                  className={`flex min-h-[34px] shrink-0 items-center gap-3 rounded-lg px-3 py-1 text-left text-[13px] font-medium leading-[1.3] ${
                    sidebarCollapsed ? "w-10 justify-center px-0" : "w-full"
                  } ${active ? "bg-[#E3ECF2] text-primary" : "text-[#4E505A] hover:bg-[#F6F6F6]"}`}
                >
                  <NavIcon id={item.id} icon={item.icon} />
                  {!sidebarCollapsed && <span className="min-w-0">{item.label}</span>}
                </button>
              );
                })}
              </div>
            ))}
          </nav>
        </div>
        <div className="flex shrink-0 flex-col gap-4 pt-2">
          <button
            type="button"
            title="Settings"
            onClick={() => {
              setMobileNavOpen(false);
              setSettingsOpen(true);
            }}
            className={`flex h-[41px] items-center gap-3 rounded-lg py-2.5 text-sm font-medium ${
              sidebarCollapsed ? "justify-center" : "px-6"
            } ${settingsOpen ? "bg-[#E3ECF2] text-primary" : "text-[#4E505A] hover:bg-[#F6F6F6]"}`}
          >
            <NavIcon id="settings" />
            {!sidebarCollapsed && "Settings"}
          </button>
          <button
            type="button"
            title="Logout"
            onClick={onLogout}
            className={`flex h-[70px] items-center gap-3 border-t-[0.5px] border-[#E2DFDF] text-sm font-medium text-danger ${
              sidebarCollapsed ? "justify-center" : "px-6 pb-5 pt-[20.5px]"
            }`}
          >
            <NavIcon id="logout" />
            {!sidebarCollapsed && "Logout"}
          </button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
      <header className="relative z-20 flex h-16 items-center justify-between gap-3 border-b-[0.5px] border-[#E2DFDF] bg-white px-4 md:px-6">
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            onClick={() => (isDesktop ? setSidebarCollapsed((value) => !value) : setMobileNavOpen(true))}
            aria-pressed={isDesktop ? sidebarCollapsed : mobileNavOpen}
            aria-label={isDesktop ? (sidebarCollapsed ? "Open sidebar" : "Close sidebar") : "Open menu"}
            className="grid size-8 shrink-0 place-items-center rounded-xl border-[0.5px] border-[#E2DFDF] bg-[#F6F6F6] max-lg:size-10"
          >
            <img src="/figma/layout.svg" alt="" className="size-6 max-w-none" />
          </button>
          <h1 className="truncate text-[18px] font-semibold leading-[1.5] text-ink">{pageTitle}</h1>
        </div>

        <div className="flex shrink-0 items-center gap-2 sm:gap-4">
        <button
          type="button"
          onClick={() => setMobileSearchOpen((value) => !value)}
          aria-label="Search"
          aria-expanded={mobileSearchOpen}
          className="grid size-10 place-items-center rounded-xl bg-[#F6F6F6] md:hidden"
        >
          <img src="/figma/search.svg" alt="" className="size-[18px] max-w-none" />
        </button>
        <label className={`h-10 w-[258px] items-center gap-3 overflow-hidden rounded-xl bg-[#F6F6F6] px-2 max-md:absolute max-md:inset-x-4 max-md:top-[72px] max-md:w-auto max-md:shadow-[0_8px_24px_rgba(38,38,38,0.12)] ${mobileSearchOpen ? "flex" : "hidden md:flex"}`}>
          <img src="/figma/search.svg" alt="" className="size-[18px] max-w-none" />
          <input
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Search"
            className="w-full bg-transparent text-sm leading-[1.5] text-[#4E505A] outline-none placeholder:text-[#4E505A]"
          />
        </label>

        <div ref={notesRef} className="relative">
          <button
            type="button"
            onClick={() => setNotesOpen((value) => !value)}
            aria-expanded={notesOpen}
            className="grid size-10 place-items-center rounded-xl border-[0.5px] border-[#E2DFDF] bg-white"
            aria-label="Notifications"
          >
            <img src="/figma/bell.svg" alt="" className="size-6 max-w-none" />
          </button>
          {notesOpen && (
            <div className="absolute right-0 top-[52px] z-40 w-[340px] overflow-hidden rounded-2xl border border-line bg-white p-4 shadow-[0_12px_32px_rgba(23,48,70,0.12)] max-sm:fixed max-sm:inset-x-4 max-sm:top-[72px] max-sm:w-auto">
              <div className="flex items-center justify-between gap-3">
                <p className="inline-flex items-center gap-2 text-sm font-semibold text-ink">
                  <img src="/figma/bell.svg" alt="" className="size-[18px] max-w-none" />
                  Open Alerts
                </p>
                <span className="rounded-full bg-[#FDECEE] px-2.5 py-0.5 text-[12px] font-medium text-danger">
                  {bellAlerts.filter((item) => item.level === "Critical").length} Critical
                </span>
              </div>
              {bellAlerts.length ? (
                <ul className="mt-3 flex flex-col gap-2">
                  {bellAlerts.map((item) => (
                    <li key={item.id} className="rounded-xl bg-[#F6F8FA] px-3 py-2.5">
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-[12px] font-semibold leading-[1.5] text-ink">{item.title}</p>
                        <span className={`shrink-0 text-[11px] font-medium ${item.level === "Critical" ? "text-danger" : "text-warning"}`}>{item.level}</span>
                      </div>
                      <p className="text-[12px] leading-[1.5] text-muted">{item.body}</p>
                      <p className="text-[11px] leading-[1.5] text-muted">{item.time}</p>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="mt-3 rounded-xl bg-[#F3F6F9] px-3 py-4 text-center">
                  <p className="text-[12px] font-semibold leading-[1.5] text-ink">All caught up</p>
                  <p className="text-[12px] leading-[1.5] text-muted">No critical or warning alerts right now.</p>
                </div>
              )}
              <div className="mt-3 flex flex-col gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setNotesOpen(false);
                    setSettingsOpen(false);
                    setActiveNav("alerts");
                  }}
                  className="inline-flex h-10 w-full items-center justify-center gap-2 rounded-xl border border-primary text-sm font-medium text-primary hover:bg-[#F8F6F6]"
                >
                  View All Alerts
                </button>
                {bellAlerts.length > 0 && (
                  <button type="button" onClick={() => setAlertsRead(true)} className="text-[12px] text-muted hover:text-ink">
                    Mark all as read
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
        <span aria-label={user.fullName} title={user.fullName} className="grid size-10 place-items-center rounded-xl bg-[#E3ECF2] text-sm font-semibold text-primary">{initials(user.fullName)}</span>
        <button
          type="button"
          onClick={() => setAiOpen(true)}
          aria-label="Ask AI"
          className="inline-flex h-10 w-[95px] items-center justify-center gap-2 rounded-xl bg-primary px-2 text-sm font-medium text-white hover:bg-primary-hover max-sm:w-10"
        >
          <img src="/figma/ai.svg" alt="" className="size-[18px] max-w-none" />
          <span className="max-sm:hidden">Ask AI</span>
        </button>
        </div>
      </header>

        <main className="min-w-0 flex-1 px-4 pb-6 pt-[23px] md:px-6">
          {settingsOpen ? (
            <SettingsView user={user} canManage={canManage} />
          ) : activeNav === "performance" ? (
            <PerformanceView
              period={period}
              periods={periods}
              branch={branch}
              search={search}
              openMenu={openMenu}
              setOpenMenu={setOpenMenu}
              setPeriod={setPeriod}
              setBranch={setBranch}
              menusRef={menusRef}
            />
          ) : activeNav === "financials" ? (
            <FinancialsView
              period={period}
              periods={periods}
              branch={branch}
              search={search}
              openMenu={openMenu}
              setOpenMenu={setOpenMenu}
              setPeriod={setPeriod}
              setBranch={setBranch}
              menusRef={menusRef}
            />
          ) : activeNav === "sales" ? (
            <SalesView
              period={period}
              periods={periods}
              branch={branch}
              search={search}
              openMenu={openMenu}
              setOpenMenu={setOpenMenu}
              setPeriod={setPeriod}
              setBranch={setBranch}
              menusRef={menusRef}
            />
          ) : activeNav === "users" ? (
            <UsersView currentUser={user} onCurrentUserChange={onUserChange} openMenu={openMenu} setOpenMenu={setOpenMenu} menusRef={menusRef} />
          ) : activeNav === "company" ? (
            <CompanyView onSaved={(company) => onUserChange({ ...user, companyName: company.name })} />
          ) : activeNav === "products" ? (
            <ProductsView openMenu={openMenu} setOpenMenu={setOpenMenu} menusRef={menusRef} />
          ) : activeNav === "branches" && !__DEMO_WITHOUT_API__ ? (
            <BranchesLiveView canManage={canManage} openMenu={openMenu} setOpenMenu={setOpenMenu} menusRef={menusRef} onOpenPerformance={openPerformance} />
          ) : activeNav === "alerts" ? (
            <AlertsView />
          ) : activeNav === "reports" ? (
            <ReportsView />
          ) : activeNav === "forecast" ? (
            <ForecastView branch={branch} openMenu={openMenu} setOpenMenu={setOpenMenu} setBranch={setBranch} menusRef={menusRef} />
          ) : activeNav === "budgets" ? (
            <BudgetsView openMenu={openMenu} setOpenMenu={setOpenMenu} menusRef={menusRef} />
          ) : pageViews[activeNav] ? (
            (() => {
              const View = pageViews[activeNav];
              return (
                <View
                  period={period}
                  periods={periods}
                  branch={branch}
                  search={search}
                  openMenu={openMenu}
                  setOpenMenu={setOpenMenu}
                  setPeriod={setPeriod}
                  setBranch={setBranch}
                  menusRef={menusRef}
                  onAskAi={() => setAiOpen(true)}
                  onOpenPerformance={openPerformance}
                />
              );
            })()
          ) : activeNav !== "overview" ? (
            <EmptyPage title={pageTitle} />
          ) : (
            <div className="flex flex-col">
              <div ref={menusRef} className="flex flex-wrap items-center gap-4">
                <Menu
                  open={openMenu === "period"}
                  label={period}
                  onToggle={() => setOpenMenu(openMenu === "period" ? null : "period")}
                  options={periods}
                  onSelect={(value) => {
                    setPeriod(value);
                    setOpenMenu(null);
                  }}
                />
                <Menu
                  open={openMenu === "branch"}
                  label={branch}
                  onToggle={() => setOpenMenu(openMenu === "branch" ? null : "branch")}
                  options={["All branches", ...names]}
                  onSelect={(value) => {
                    setBranch(value);
                    setOpenMenu(null);
                  }}
                />
                <button
                  type="button"
                  onClick={downloadOverview}
                  className="ml-auto inline-flex h-11 items-center gap-2 rounded-xl border border-primary bg-[#F8F6F6] p-3 text-sm font-medium text-primary"
                >
                  Export Report
                  <img src="/figma/download.svg" alt="" className="size-[22px] max-w-none" />
                </button>
              </div>

              <section className="mt-6 grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-5">
                {cards.map((card, index) => (
                  <article key={card.label} className={`flex flex-col gap-2 rounded-[20px] border-[0.2px] border-[#E2DFDF] px-4 py-6 ${index % 2 === 0 ? "bg-[#E3ECF2]" : "bg-[#ECF2F6]"}`}>
                    <p className="text-sm font-medium leading-[1.5] text-ink">{card.label}</p>
                    <p className="whitespace-nowrap text-[clamp(18px,1.5vw,24px)] font-semibold leading-[1.5]">{card.value}</p>
                    <Delta positive={card.positive}>{card.delta}</Delta>
                  </article>
                ))}
              </section>

              <section className="mt-6 grid grid-cols-1 items-stretch gap-6 xl:grid-cols-[minmax(0,723fr)_minmax(280px,421fr)]">
                <article className="flex h-[306px] flex-col gap-4 overflow-hidden rounded-[20px] bg-white/80 p-6">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <h2 className="text-sm font-medium leading-[1.5]">Sales trends</h2>
                    <div className="flex flex-wrap items-center gap-4 text-[12px] leading-4 text-ink max-sm:gap-2">
                      <span className="inline-flex items-center py-0.5 pl-1 pr-2">
                        <img src="/figma/dot.svg" alt="" className="size-3 max-w-none" />
                        This Month
                      </span>
                      <span className="inline-flex items-center py-0.5 pl-1 pr-2">
                        <img src="/figma/dashed.svg" alt="" className="size-3 max-w-none" />
                        Same month last yaer
                      </span>
                    </div>
                  </div>
                  <div className="flex min-h-0 flex-1 gap-4">
                    <div className="flex h-full flex-col justify-between text-right text-[12px] leading-4 text-black/50">
                      <span>30K</span>
                      <span>20K</span>
                      <span>10K</span>
                      <span>0</span>
                    </div>
                    <div className="relative min-w-0 flex-1">
                      <img src="/figma/line-a.svg" alt="" className="absolute inset-0 size-full max-w-none" />
                      <img src="/figma/line-b.svg?v=2" alt="" className="absolute inset-0 size-full max-w-none" />
                      <div className="absolute inset-x-0 bottom-0 flex text-center text-[12px] leading-4 text-black/50">
                        {["5", "10", "15", "20", "25", "30", ""].map((tick) => (
                          <span key={tick || "end"} className="flex-1">{tick}</span>
                        ))}
                      </div>
                    </div>
                  </div>
                </article>

                <article className="flex h-[306px] flex-col gap-4 overflow-hidden rounded-[20px] bg-white/80 p-6">
                  <div>
                    <h2 className="text-sm font-medium leading-[1.5]">Sales by Branch of Total Sales %</h2>
                    <p className="text-[12px] leading-[1.5] text-black/50">
                      Total Revenue: SAR {(revenue / 1000000).toFixed(2)}M
                    </p>
                  </div>
                  <ul className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto [&>li:first-child]:mt-auto [&>li:last-child]:mb-auto">
                    {visibleBranches.map((item) => {
                      const bar = branchBars[item.share] ?? { width: 24 + item.share * 1.7, color: "#4280A7" };
                      return (
                      <li key={item.name} className="flex items-center gap-1">
                        <span title={item.name} className="w-[83px] shrink-0 truncate text-[12px] font-medium leading-[1.5] text-[#4E505A]">{item.name}</span>
                        <span className="flex h-6 min-w-0 flex-1 items-center">
                          <span
                            className="flex h-6 max-w-full items-center rounded-lg px-2 text-[12px] font-normal leading-[1.5] text-white"
                            style={{ width: bar.width, backgroundColor: bar.color }}
                          >
                            {item.share}%
                          </span>
                        </span>
                        <span className="text-[12px] leading-[1.5] text-black/50">{formatNumber(item.sales)} SAR</span>
                      </li>
                      );
                    })}
                    {visibleBranches.length === 0 && (
                      <li className="col-span-3 py-6 text-center text-sm text-muted">No branches match this search.</li>
                    )}
                  </ul>
                </article>
              </section>

              <section className="mt-6 grid grid-cols-1 items-stretch gap-6 xl:grid-cols-[minmax(0,723fr)_minmax(280px,421fr)]">
                <article className="min-w-0 rounded-[20px] bg-white/80 p-6">
                  <div className="mb-4 flex h-[21px] items-center justify-between">
                    <h2 className="text-sm font-semibold leading-[1.5]">Branchs summary</h2>
                    <button
                      type="button"
                      onClick={() => {
                        setBranch("All branches");
                        setSearch("");
                        setActiveNav("performance");
                      }}
                      className="text-[12px] font-medium leading-[1.5] text-secondary"
                    >
                      View All Branches
                    </button>
                  </div>
                  <div className="overflow-x-auto">
                    <table className={`table-fixed text-left text-sm ${summaryColumns.widths ? "" : "w-full min-w-[640px]"}`} style={summaryColumns.widths ? { width: columnTableWidth(summaryColumns.widths) } : undefined}>
                      <ColumnSizer widths={summaryColumns.widths} />
                      <thead ref={summaryColumns.headRef} className="text-[12px] text-muted">
                        <tr className="border-b border-line">
                          {["Branch Name", "Sales (SAR)", "Budget Achievement %", "Operating Contribution", "Status"].map((label, index) => (
                            <ResizableTh key={label} index={index} onResizeStart={summaryColumns.onResizeStart} className="pb-3 font-medium">{label}</ResizableTh>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {visibleBranches.map((item) => (
                          <tr key={item.name} className="border-b border-line last:border-0">
                            <td className="py-3.5 font-semibold">{item.name}</td>
                            <td className="py-2">
                              <div className="text-sm font-normal leading-[1.5]">{formatNumber(item.sales)}</div>
                              <div className="text-[12px] leading-[1.5] text-black/50">
                                {formatNumber(item.orders)} {item.name === "Jeddah 01" ? "orders" : "Orders"}
                              </div>
                            </td>
                            <td className="py-2">
                              <div className={`text-sm font-normal leading-[1.5] ${item.budget >= 100 ? "text-[#359839]" : "text-danger"}`}>
                                {item.budget}%
                              </div>
                              <div className="text-[12px] text-muted">
                                Var: {formatSigned(item.budgetVar)}%
                              </div>
                            </td>
                            <td className="py-2">
                              <div className="text-sm font-normal leading-[1.5]">
                                {item.contribution < 0 ? "-" : ""}
                                {formatNumber(item.contribution)}
                              </div>
                              <div className="text-[12px] text-muted">
                                Margin: {formatSigned(item.margin)}%
                              </div>
                            </td>
                            <td className="py-2">
                              <span className={`inline-flex h-[26px] items-center gap-2 rounded-xl px-2.5 py-1 text-[12px] font-medium leading-[1.5] ${statusClass(item.status)}`}>
                                <span className="h-1.5 w-1.5 rounded-full bg-current" />
                                {item.status}
                              </span>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    {visibleBranches.length === 0 && (
                      <p className="py-8 text-center text-sm text-muted">No branches match this search.</p>
                    )}
                  </div>
                </article>

                <article className="flex h-[345px] flex-col gap-4 overflow-hidden rounded-[20px] bg-white/80 p-6">
                  <div className="flex h-[21px] items-center justify-between">
                    <h2 className="text-sm font-semibold leading-[1.5]">Alerts</h2>
                    <button type="button" onClick={() => setActiveNav("alerts")} className="text-[12px] font-medium leading-[1.5] text-secondary">
                      View All
                    </button>
                  </div>
                  <div className="flex flex-col gap-2">
                  <div className="flex items-center text-[12px] font-medium leading-[1.5]">
                    {alertTabs.map((tab) => (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => setAlertTab(tab.id)}
                        className={`flex h-8 items-center justify-center rounded-xl p-3 ${
                          alertTab === tab.id ? "bg-[#ECF2F6] text-primary" : "text-black/50"
                        }`}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>
                  <ul className="border-t border-[#E2DFDF]">
                    {visibleAlerts.map((item) => (
                      <li key={item.id} className="flex items-start justify-between gap-3 py-2">
                        <div className="min-w-0">
                          <p className="truncate text-sm font-normal leading-[1.5]">{item.title}</p>
                          <p className="text-[12px] leading-[1.5] text-black/50">{item.meta}</p>
                        </div>
                        <button type="button" className="shrink-0 text-[12px] font-normal leading-[1.5] text-secondary">
                          View
                        </button>
                      </li>
                    ))}
                    {visibleAlerts.length === 0 && (
                      <li className="py-8 text-center text-sm text-muted">No alerts for this filter.</li>
                    )}
                  </ul>
                  </div>
                </article>
              </section>
            </div>
          )}
        </main>
      </div>
      {aiOpen && <AiDrawer onClose={() => setAiOpen(false)} />}
    </div>
  );
}

// Suggested questions from the Figma "Ask AI Right Drawer" frame.
const aiSuggestions = [
  { title: "Why did waste increase in Riyadh 01?", hint: "Analyze overproduction & prep logs this week" },
  { title: "Which menu items should we reprice?", hint: "Show Stars & Puzzles with highest margin upside" },
  { title: "Summarize Dammam 01 POS sync issue", hint: "Check impact on today's revenue & reconciliation" },
  { title: "Staffing plan for Thursday peak hour", hint: "Recommend shift coverage for 9–10 PM rush" },
];

// Canned answers until the AI backend exists.
const aiAnswers = {
  "Why did waste increase in Riyadh 01?": ["Overproduction is 41% of waste; Brioche buns were over-prepped by ~48 pcs/night.", "Fresh Romaine expired twice this week (FIFO not followed).", "Suggestion: cut evening bun prep by 15% on Sun–Wed."],
  "Which menu items should we reprice?": ["Truffle Burger (Puzzle): high margin, low volume — promote, keep price.", "Classic Fries (Plowhorse): +SAR 1 keeps it below competitors.", "Chicken Wrap (Dog): review or remove."],
  "Summarize Dammam 01 POS sync issue": ["No POS sales received for 3 hours (offline sync batch pending).", "Gap vs ERP today: −SAR 6,400.", "Reconcile once the Foodics batch lands; Z-report already verified."],
  "Staffing plan for Thursday peak hour": ["Thursday 9–10 PM is the busiest hour (14.2% of daily orders).", "Add 2 staff in Jeddah 01 and Dammam 01 between 6:30 PM and 11:30 PM.", "The other branches have enough staff."],
};

function AiDrawer({ onClose }) {
  const { text: withBranches } = useBranches();
  const suggestions = aiSuggestions.map((item) => ({ ...item, title: withBranches(item.title) }));
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState([]);

  useEffect(() => {
    function onKey(event) {
      if (event.key === "Escape") onClose();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  function send(text) {
    const value = text.trim();
    if (!value) return;
    const question = aiSuggestions.find((item) => withBranches(item.title) === value)?.title;
    const answer = aiAnswers[question] ?? ["I'll break that down from this month's branch data.", "Jeddah 01 is still the largest share of sales.", "Riyadh 01 is the branch currently under budget."];
    setMessages((current) => [
      ...current,
      { role: "user", text: value },
      { role: "assistant", points: answer.map(withBranches) },
    ]);
    setDraft("");
  }

  return (
    <aside role="dialog" aria-label="Ask BranchEye AI" className="fixed inset-y-0 right-0 z-40 flex w-[420px] flex-col bg-white shadow-[-12px_0_32px_rgba(23,48,70,0.08)] max-sm:w-full">
      <div className="flex shrink-0 items-start justify-between gap-3 border-b border-line px-5 py-4">
        <div>
          <p className="inline-flex items-center gap-2 text-sm font-semibold text-ink">
            <Icon name="spark" className="h-[18px] w-[18px] text-primary" />
            Ask BranchEye AI
          </p>
          <p className="mt-0.5 text-[12px] leading-[1.5] text-muted">Suggested questions based on your live data</p>
        </div>
        <button type="button" onClick={onClose} className="grid h-8 w-8 place-items-center rounded-lg text-ink hover:bg-black/5" aria-label="Close">
          <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden="true">
            <path d="M7 7l10 10M17 7L7 17" />
          </svg>
        </button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-5 py-4">
        {messages.map((message, index) =>
          message.role === "user" ? (
            <p key={index} className="ml-auto w-fit max-w-[85%] rounded-xl bg-primary px-3 py-2 text-[12px] leading-[1.5] text-white">
              {message.text}
            </p>
          ) : (
            <div key={index} className="rounded-xl border border-line bg-white px-3.5 py-3">
              <ul className="flex list-disc flex-col gap-1 pl-4 text-[12px] leading-[1.5] text-ink">
                {message.points.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </div>
          ),
        )}
        <div className="flex flex-col gap-2.5">
          {suggestions
            .filter((item) => !messages.some((message) => message.text === item.title))
            .map((item) => (
              <button key={item.title} type="button" onClick={() => send(item.title)} className="rounded-xl bg-[#EEF3F7] px-3.5 py-2.5 text-left hover:bg-[#E3ECF2]">
                <span className="block text-[12px] font-semibold leading-[1.5] text-ink">{item.title}</span>
                <span className="block text-[12px] leading-[1.5] text-muted">{item.hint}</span>
              </button>
            ))}
        </div>
      </div>

      <form
        className="flex shrink-0 items-center gap-2 border-t border-line px-5 py-4"
        onSubmit={(event) => {
          event.preventDefault();
          send(draft);
        }}
      >
        <input
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          placeholder="Ask anything about your branches..."
          aria-label="Ask anything about your branches"
          className="h-10 min-w-0 flex-1 rounded-xl border border-line px-3 text-[12px] text-ink outline-none placeholder:text-muted focus:border-secondary"
        />
        <button type="submit" disabled={!draft.trim()} className="inline-flex h-10 items-center rounded-xl bg-primary px-4 text-sm font-medium text-white hover:bg-primary-hover disabled:opacity-50">
          Send
        </button>
      </form>
    </aside>
  );
}
