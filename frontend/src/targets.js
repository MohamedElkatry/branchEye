import { useEffect, useState } from "react";
import { getSettings, messageOf } from "./auth/api";

// The targets of the Figma pages, for the demo without an API.
const demoTargets = { foodCostPercent: 30.6, wastePercent: 1, expensesPercent: 73 };

// The company's targets, in % of net sales: null for one that isn't set, undefined until they load.
export function useTargets() {
  const [targets, setTargets] = useState(__DEMO_WITHOUT_API__ ? demoTargets : {});
  useEffect(() => {
    if (!__DEMO_WITHOUT_API__) getSettings().then((settings) => setTargets(settings.targets), messageOf);
  }, []);
  return targets;
}

export const formatTarget = (value) => `${value.toLocaleString("en-US", { minimumFractionDigits: 1 })}%`;

// The note and tone of a KPI card whose figure should stay at or under its target.
export function targetNote(actual, target) {
  if (target === undefined) return {};
  if (target === null) return { note: "No target set" };
  return actual > target ? { note: `Target: ${formatTarget(target)} · above target`, tone: "warn" } : { note: `Target: ${formatTarget(target)} · on track`, tone: "up" };
}
