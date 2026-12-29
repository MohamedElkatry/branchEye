// Sidebar pages, in the same sections, order and names as the Figma sidebar.
// Administration isn't in Figma yet. permission: only users who have it see the page. icon: a kit icon.
export const sections = ["Analytics & Operations", "Supply Chain & Inventory", "Finance & Control", "Administration"];

export const pages = [
  { id: "overview", section: sections[0], label: "Overview" },
  { id: "performance", section: sections[0], label: "Branches Performance" },
  { id: "sales", section: sections[0], label: "Sales" },
  { id: "peak-hours", section: sections[0], label: "Peak Hours" },
  { id: "branches", section: sections[0], label: "Branches", title: "Branches Directory" },
  { id: "menu", section: sections[0], label: "Menu", title: "Menu Engineering" },
  { id: "forecast", section: sections[0], label: "Forecast" },
  { id: "insights", section: sections[0], label: "Insights" },
  { id: "inventory", section: sections[1], label: "Inventory" },
  { id: "waste", section: sections[1], label: "Waste" },
  { id: "purchase-requests", section: sections[1], label: "Purchase Requests" },
  { id: "purchase-orders", section: sections[1], label: "Purchase Orders" },
  { id: "suppliers", section: sections[1], label: "Suppliers & Prices" },
  { id: "financials", section: sections[2], label: "Financials" },
  { id: "cost-centers", section: sections[2], label: "Cost Centers" },
  { id: "reconciliation", section: sections[2], label: "POS Sync", title: "POS vs ERP Reconciliation" },
  { id: "budgets", section: sections[2], label: "Budgets", title: "Sales Budgets" },
  { id: "alerts", section: sections[2], label: "Alerts" },
  { id: "reports", section: sections[2], label: "Reports" },
  { id: "users", section: sections[3], label: "Users", permission: "users.manage", icon: "users" },
  { id: "company", section: sections[3], label: "Company", title: "Company Profile", permission: "company.manage", icon: "store" },
  { id: "products", section: sections[3], label: "Products", permission: "company.manage", icon: "tag" },
];
