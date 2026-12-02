export const OWNER = "owner";

export const roles = [
  { id: "ceo", label: "CEO" },
  { id: "ops", label: "Operations Manager" },
  { id: "branch", label: "Branch Manager" },
  { id: "inventory", label: "Inventory & Purchasing" },
  { id: "finance", label: "Finance" },
  { id: "it", label: "IT / System Admin" },
];

export const ownerRole = { id: OWNER, label: "BranchEye Owner" };

// Default page access per role, taken from the "BranchEye — صلاحيات الأدوار" doc.
// The owner can change these from the Roles & Pages screen.
export const defaultAccess = {
  ceo: ["overview", "performance", "financials", "forecast", "alerts", "reports", "budgets", "settings", "ask-ai"],
  ops: [
    "overview", "performance", "sales", "peak-hours", "branches", "menu", "inventory", "waste",
    "insights", "forecast", "alerts", "purchase-requests", "reports", "settings", "ask-ai",
  ],
  branch: [
    "overview", "sales", "peak-hours", "inventory", "waste", "forecast", "alerts",
    "purchase-requests", "settings", "ask-ai",
  ],
  inventory: [
    "overview", "inventory", "waste", "forecast", "alerts", "purchase-requests",
    "purchase-orders", "suppliers", "settings", "ask-ai",
  ],
  finance: ["overview", "financials", "suppliers", "cost-centers", "reconciliation", "reports", "settings", "ask-ai"],
  it: ["budgets", "settings"],
};
