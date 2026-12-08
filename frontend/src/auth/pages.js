// Sidebar pages, in the same sections, order and names as the Figma sidebar.
const icon = (name) => `/figma/nav-${name}.svg`;

export const sections = ["Analytics & Operations", "Supply Chain & Inventory", "Finance & Control"];

export const pages = [
  { id: "overview", section: sections[0], label: "Overview", icon: icon("overview") },
  { id: "performance", section: sections[0], label: "Branches Performance", icon: icon("performance") },
  { id: "sales", section: sections[0], label: "Sales", icon: icon("performance") },
  { id: "peak-hours", section: sections[0], label: "Peak Hours", icon: icon("forecast") },
  { id: "branches", section: sections[0], label: "Branches", title: "Branches Directory", icon: icon("overview") },
  { id: "menu", section: sections[0], label: "Menu", title: "Menu Engineering", icon: icon("reports") },
  { id: "forecast", section: sections[0], label: "Forecast", icon: icon("forecast") },
  { id: "insights", section: sections[0], label: "Insights", icon: icon("forecast") },
  { id: "inventory", section: sections[1], label: "Inventory", icon: icon("financials") },
  { id: "waste", section: sections[1], label: "Waste", icon: icon("alerts") },
  { id: "purchase-requests", section: sections[1], label: "Purchase Requests", icon: icon("reports") },
  { id: "purchase-orders", section: sections[1], label: "Purchase Orders", icon: icon("reports") },
  { id: "suppliers", section: sections[1], label: "Suppliers & Prices", icon: icon("performance") },
  { id: "financials", section: sections[2], label: "Financials", icon: icon("financials") },
  { id: "cost-centers", section: sections[2], label: "Cost Centers", icon: icon("financials") },
  { id: "reconciliation", section: sections[2], label: "POS Sync", title: "POS vs ERP Reconciliation", icon: icon("financials") },
  { id: "budgets", section: sections[2], label: "Budgets", title: "Sales Budgets", icon: icon("financials") },
  { id: "alerts", section: sections[2], label: "Alerts", icon: icon("alerts") },
  { id: "reports", section: sections[2], label: "Reports", icon: icon("reports") },
];
