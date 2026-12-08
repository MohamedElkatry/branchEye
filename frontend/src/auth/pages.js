// Sidebar pages, in the same sections, order and names as the Figma sidebar.
// Icons are line icons drawn to match the Figma sidebar (Hugeicons style).
const sq = (x, y) => `M${x + 2} ${y}h3a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2h-3a2 2 0 0 1-2-2v-3a2 2 0 0 1 2-2z`;
export const navIcons = {
  overview: [sq(3, 3), sq(14, 3), sq(3, 14), sq(14, 14)].join(" "),
  performance: "M3 21h18 M6 17v-6 M10 17V5 M14 17V9 M18 17v-4",
  sales: "M3 17l6-6 4 4 8-8 M15 7h6v6",
  "peak-hours": "M12 21a8 8 0 1 0 0-16 8 8 0 0 0 0 16z M12 9v4l2 2 M5 3L2 6 M19 3l3 3",
  branches: "M12 21s7-6.2 7-12a7 7 0 0 0-14 0c0 5.8 7 12 7 12z M12 12a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  menu: "M4 6h16 M4 12h16 M4 18h16",
  forecast: "M3 3v18h18 M7 15l4-4 3 3 5-6",
  insights: "M9 18h6 M10 21h4 M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2v.1h5v-.1c0-.8.4-1.5 1-2A6 6 0 0 0 12 3z",
  inventory: "M12 3 3 8l9 5 9-5-9-5z M3 12.5l9 5 9-5 M3 17l9 5 9-5",
  waste: "M4 6h16 M10 3h4 M6 6l1 14a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1l1-14 M10 10v7 M14 10v7",
  "purchase-requests": "M7 3h7l5 5v12a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z M14 3v5h5 M9 13h6 M9 17h4",
  "purchase-orders": "M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z M8 12l3 3 5-6",
  suppliers: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M2 21a7 7 0 0 1 14 0 M16 3.5a4 4 0 0 1 0 7 M18 14a6 6 0 0 1 4 7",
  financials: "M6 3h12v18l-3-2-3 2-3-2-3 2z M9 8h6 M9 12h6 M9 16h3",
  "cost-centers": "M9 8c3.9 0 7-1.3 7-3s-3.1-3-7-3-7 1.3-7 3 3.1 3 7 3z M2 5v5c0 1.7 3.1 3 7 3 M2 10v5c0 1.7 3.1 3 7 3 M15 22c3.9 0 7-1.3 7-3v-5 M8 14v5c0 1.7 3.1 3 7 3 M15 16c3.9 0 7-1.3 7-3s-3.1-3-7-3-7 1.3-7 3 3.1 3 7 3z",
  reconciliation: "M12 21a9 9 0 1 1 0-18 9 9 0 0 1 0 18z M16 12a4 4 0 1 1-1.2-2.8 M16 6.5v3h-3",
  budgets: "M9 3h6v3H9z M8 4.5H6a1 1 0 0 0-1 1V20a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V5.5a1 1 0 0 0-1-1h-2 M9 12h6 M9 16h4",
  alerts: "M6 9a6 6 0 1 1 12 0c0 7 3 8 3 8H3s3-1 3-8 M10 21a2 2 0 0 0 4 0",
  reports: "M6 3h8l5 5v13H6z M14 3v5h5 M9 13h6 M9 17h6",
  settings: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z",
};

export const sections = ["Analytics & Operations", "Supply Chain & Inventory", "Finance & Control"];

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
];
