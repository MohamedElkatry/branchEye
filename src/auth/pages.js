// Every page of the restaurant dashboard. The sidebar is built from this list,
// filtered by what the current role is allowed to see.
const icon = (name) => `/figma/nav-${name}.svg`;

export const pages = [
  { id: "overview", label: "Overview", icon: icon("overview") },
  { id: "performance", label: "Performance", title: "Branches Performance", icon: icon("performance") },
  { id: "financials", label: "Financials", icon: icon("financials") },
  { id: "sales", label: "Sales", icon: icon("performance") },
  { id: "peak-hours", label: "Peak Hours", icon: icon("forecast") },
  { id: "branches", label: "Branches", icon: icon("overview") },
  { id: "menu", label: "Menu", icon: icon("reports") },
  { id: "inventory", label: "Inventory", icon: icon("financials") },
  { id: "waste", label: "Waste", icon: icon("alerts") },
  { id: "insights", label: "Insights", icon: icon("forecast") },
  { id: "forecast", label: "Forecast", icon: icon("forecast") },
  { id: "alerts", label: "Alerts", icon: icon("alerts") },
  { id: "purchase-requests", label: "Purchase Requests", icon: icon("reports") },
  { id: "purchase-orders", label: "Purchase Orders", icon: icon("reports") },
  { id: "suppliers", label: "Suppliers & Prices", icon: icon("performance") },
  { id: "cost-centers", label: "Cost Centers", icon: icon("financials") },
  { id: "reconciliation", label: "POS vs ERP", title: "POS vs ERP Reconciliation", icon: icon("financials") },
  { id: "reports", label: "Reports", icon: icon("reports") },
];

// Not sidebar pages, but the owner can switch them on/off per role too.
export const features = [
  { id: "settings", label: "Settings", icon: icon("settings") },
  { id: "ask-ai", label: "Ask AI", icon: icon("forecast") },
];

export const allPageIds = [...pages, ...features].map((page) => page.id);

export function pageById(id) {
  return [...pages, ...features].find((page) => page.id === id);
}

// Pages of the BranchEye owner (platform admin) dashboard.
export const ownerPages = [
  { id: "admin-permissions", label: "Roles & Pages", icon: icon("settings") },
  { id: "admin-restaurants", label: "Restaurants", icon: icon("overview") },
  { id: "admin-licenses", label: "Licenses", icon: icon("reports") },
];
