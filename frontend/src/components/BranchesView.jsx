import { useState } from "react";
import { Banner, Button, Card, Filter, InfoRows, KpiCard, Pill, SearchBox, Table, downloadCsv, money, td, tr, useToast } from "./kit";

// Mock branch directory until the ERP/POS master data arrives.
export const directory = [
  { name: "Riyadh 01", district: "Al Olaya", city: "Riyadh", manager: "Fahad A.", hours: "11a – 1a", status: "Open", lastSync: "2m ago", today: 44200, address: "Olaya St, Al Olaya, Riyadh", phone: "+966 11 205 3390", pos: "Foodics", erp: "BR-RYD-01", opened: "09/2020", staff: 16, x: 50, y: 42 },
  { name: "Jeddah 01", district: "Al Rawdah", city: "Jeddah", manager: "Noura S.", hours: "11a – 2a", status: "Open", lastSync: "1m ago", today: 38910, address: "Prince Sultan Rd, Al Rawdah, Jeddah", phone: "+966 12 664 2201", pos: "Foodics", erp: "BR-JED-01", opened: "06/2021", staff: 26, x: 22, y: 58 },
  { name: "Riyadh 02", district: "Hittin", city: "Riyadh", manager: "Tariq M.", hours: "12p – 1a", status: "Open", lastSync: "4m ago", today: 31150, address: "Takhassusi St, Hittin, Riyadh", phone: "+966 11 482 7714", pos: "Foodics", erp: "BR-RYD-02", opened: "01/2022", staff: 21, x: 55, y: 62 },
  { name: "Dammam 01", district: "Al Faisaliyah", city: "Dammam", manager: "Omar K.", hours: "11a – 12a", status: "Sync Issue", lastSync: "3h ago", today: 17160, address: "King Fahd Rd, Al Faisaliyah, Dammam", phone: "+966 13 847 9910", pos: "Foodics", erp: "BR-DMM-01", opened: "03/2023", staff: 18, x: 80, y: 40 },
];

export default function BranchesView({ openMenu, setOpenMenu, menusRef, onOpenPerformance }) {
  const [query, setQuery] = useState("");
  const [city, setCity] = useState("All Cities");
  const [status, setStatus] = useState("All Statuses");
  const [selected, setSelected] = useState("Dammam 01");
  const [toast, showToast] = useToast();

  const rows = directory.filter((item) => {
    const text = query.trim().toLowerCase();
    return (
      (!text || `${item.name} ${item.district} ${item.manager}`.toLowerCase().includes(text)) &&
      (city === "All Cities" || item.city === city) &&
      (status === "All Statuses" || item.status === status)
    );
  });
  const current = directory.find((item) => item.name === selected);
  const issues = directory.filter((item) => item.status !== "Open");
  const cell = `${td} whitespace-nowrap`;
  const label = (item) => `${item.name} - ${item.district}`;

  function exportCsv() {
    downloadCsv("branches.csv", [["Branch", "City", "Manager", "Hours", "Status", "Last Sync", "Today's Sales"], ...rows.map((item) => [label(item), item.city, item.manager, item.hours, item.status, item.lastSync, item.today])]);
    showToast("Branches list exported successfully");
  }

  return (
    <div className="flex flex-col gap-6">
      <div ref={menusRef} className="flex flex-wrap items-center gap-3">
        <SearchBox value={query} onChange={setQuery} placeholder="Search by branch or manager..." className="w-full sm:w-[260px]" />
        <Filter id="city" value={city} options={["All Cities", ...new Set(directory.map((item) => item.city))]} onChange={setCity} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Filter id="status" value={status} options={["All Statuses", "Open", "Sync Issue"]} onChange={setStatus} openMenu={openMenu} setOpenMenu={setOpenMenu} />
        <Button icon="download" onClick={exportCsv} className="ml-auto">
          Export
        </Button>
      </div>

      <section className="grid grid-cols-1 gap-6 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard label="Total Branches" value={directory.length} icon="home-03" note={`${new Set(directory.map((item) => item.city)).size} cities · all active`} />
        <KpiCard label="Open Now" value={directory.filter((item) => item.status === "Open").length} icon="checkmark-circle-01" note="Per working hours" tone="up" />
        <KpiCard label="Sync Issues" value={issues.length} icon="alert-circle" note={issues.length ? `Last sync ${issues[0].lastSync.replace("h ago", " hours ago")}` : "All branches synced"} tone={issues.length ? "down" : "up"} />
        <KpiCard label="Today's Sales" prefix="SAR" value={money(directory.reduce((sum, item) => sum + item.today, 0))} icon="file-dollar" note="▲ 5.1% vs same day last week" tone="up" />
      </section>

      <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[2.6fr_1fr]">
        <Card title="Branches List">
          <Table head={["Branch", "City", "Manager", "Hours", "Status", "Last Sync", "Today's Sales", "Details"]} minWidth={0}>
            {rows.map((item) => (
              <tr key={item.name} className={`${tr} ${item.name === selected ? "bg-secondary-soft/50" : ""}`}>
                <td className={`${cell} font-medium`}>{label(item)}</td>
                <td className={cell}>{item.city}</td>
                <td className={cell}>{item.manager}</td>
                <td className={cell}>{item.hours}</td>
                <td className={cell}>
                  <Pill tone={item.status === "Open" ? "success" : "danger"}>{item.status}</Pill>
                </td>
                <td className={cell}>{item.lastSync}</td>
                <td className={cell}>SAR {money(item.today)}</td>
                <td className={cell}>
                  <button type="button" onClick={() => setSelected(item.name)} className="font-medium text-secondary hover:underline">
                    View
                  </button>
                </td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={8} className="py-8 text-center text-[12px] text-muted">
                  No branches match your filters.
                </td>
              </tr>
            )}
          </Table>
        </Card>

        <Card title="Selected Branch Details">
          <div className="flex flex-col gap-4">
            <h3 className="text-base font-semibold leading-[1.5] text-ink">{label(current)}</h3>
            <Button variant="primary" icon="plus" onClick={() => onOpenPerformance?.(current.name)}>
              Open Branch Performance
            </Button>
            <InfoRows
              rows={[
                ["Address", current.address],
                ["Phone", current.phone],
                ["POS", current.pos],
                ["ERP Code", current.erp],
                ["Opened", current.opened],
                ["Staff", current.staff],
              ]}
            />
            {current.status !== "Open" && <Banner>No POS sales received for 3 hours</Banner>}
          </div>
        </Card>
      </section>

      <Card title="Branches Map" action={<span className="text-[12px] text-muted">Saudi Arabia · {directory.length} Active Locations</span>}>
        <div className="relative h-[260px] overflow-hidden rounded-xl bg-[#EEF2F5]">
          <div className="absolute inset-0 grid grid-cols-3 grid-rows-2">
            {Array.from({ length: 6 }, (_, index) => (
              <span key={index} className="border border-white/70" />
            ))}
          </div>
          {directory.map((item) => (
            <button
              key={item.name}
              type="button"
              onClick={() => setSelected(item.name)}
              className={`absolute inline-flex -translate-x-1/2 -translate-y-1/2 items-center gap-1.5 rounded-full border bg-white px-3 py-1 text-[11px] font-medium leading-[1.5] text-ink ${item.status === "Open" ? "border-success" : "border-danger"} ${item.name === selected ? "ring-2 ring-secondary/40" : ""}`}
              style={{ left: `${item.x}%`, top: `${item.y}%` }}
            >
              <span className={`size-2 rounded-full ${item.status === "Open" ? "bg-success" : "bg-danger"}`} />
              {label(item)}
            </button>
          ))}
        </div>
      </Card>
      {toast}
    </div>
  );
}
