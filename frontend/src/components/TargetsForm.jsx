import { useState } from "react";
import { getCompany, getSettings, messageOf, updateSettings } from "../auth/api";
import { Button, Card, Field, inputClass, useToast } from "./kit";
import { LoadingCard, useLoaded } from "./loaded";

// The Targets & Alerts tab of the Settings page (backend/README.md, "Settings"). Not in Figma yet.

const groups = [
  {
    key: "targets",
    title: "Targets",
    subtitle: "Percentages of net sales. Leave one empty for no target.",
    fields: [
      { key: "foodCostPercent", label: "Food Cost", unit: "%", max: 100 },
      { key: "wastePercent", label: "Waste", unit: "%", max: 100 },
      { key: "expensesPercent", label: "Expenses", unit: "%", max: 100 },
    ],
  },
  {
    key: "alerts",
    title: "Alert Limits",
    subtitle: "What counts as a problem. Leave one empty to turn that alert off.",
    fields: [
      { key: "foodCostPercent", label: "Food cost is above", unit: "% of net sales", max: 100 },
      { key: "wastePercent", label: "Waste is above", unit: "% of net sales", max: 100 },
      { key: "forecastGapPercent", label: "Sales differ from the forecast by more than", unit: "%", max: 100 },
      { key: "stockCoverDays", label: "Stock is enough for less than", unit: "days", max: 365 },
      { key: "reconciliationVariance", label: "POS and ERP differ by more than", unit: "a day", currency: true, max: 1_000_000_000 },
      { key: "syncGapMinutes", label: "No POS sales for", unit: "minutes", max: 7 * 24 * 60, whole: true },
    ],
  },
];

// Every value of both groups, changed by convert.
const mapValues = (settings, convert) => Object.fromEntries(groups.map(({ key, fields }) => [key, Object.fromEntries(fields.map((field) => [field.key, convert(settings[key][field.key])]))]));
const toForm = (settings) => mapValues(settings, (value) => String(value ?? ""));
const toBody = (form) => mapValues(form, (text) => (text.trim() ? Number(text) : null));

// What is wrong with the text in a field, if anything.
function problemOf(text, { max, whole }) {
  const value = text.trim();
  if (!value) return undefined;
  if ((whole ? /^\d+$/ : /^\d+(\.\d+)?$/).test(value) && Number(value) > 0 && Number(value) <= max) return undefined;
  return `Enter a ${whole ? "whole " : ""}number above 0, up to ${max.toLocaleString("en-US")}`;
}

const loadSettings = () => Promise.all([getSettings(), getCompany()]).then(([settings, company]) => ({ settings, currency: company.currency }));

export default function TargetsForm() {
  const { data, setData, failure, reload } = useLoaded(loadSettings);
  if (!data) return <LoadingCard what="targets" failure={failure} onRetry={reload} />;
  return <Form {...data} onSaved={(settings) => setData((current) => ({ ...current, settings }))} />;
}

function Form({ settings, currency, onSaved }) {
  const [form, setForm] = useState(() => toForm(settings));
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const [toast, showToast] = useToast();

  const dirty = JSON.stringify(form) !== JSON.stringify(toForm(settings));
  const valid = groups.every((group) => group.fields.every((field) => !problemOf(form[group.key][field.key], field)));

  async function save(event) {
    event.preventDefault();
    if (!dirty || !valid || busy) return;
    setFailure("");
    setBusy(true);
    try {
      const updated = await updateSettings(toBody(form));
      onSaved(updated);
      setForm(toForm(updated));
      showToast("Targets and alert limits saved");
    } catch (error) {
      setFailure(messageOf(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-6">
      <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[1fr_1.6fr]">
        {groups.map((group) => (
          <Card key={group.key} title={group.title} subtitle={group.subtitle} bodyClassName={`grid grid-cols-1 items-start gap-4 ${group.key === "alerts" ? "sm:grid-cols-2" : ""}`}>
            {group.fields.map((field) => (
              <Field key={field.key} label={field.label} hint={problemOf(form[group.key][field.key], field)}>
                <span className="flex items-center gap-2">
                  <input
                    value={form[group.key][field.key]}
                    onChange={(event) => setForm((current) => ({ ...current, [group.key]: { ...current[group.key], [field.key]: event.target.value } }))}
                    inputMode="decimal"
                    placeholder={group.key === "alerts" ? "Off" : "No target"}
                    className={`${inputClass} min-w-0`}
                  />
                  <span className="shrink-0 text-[12px] text-muted">{field.currency ? `${currency} ${field.unit}` : field.unit}</span>
                </span>
              </Field>
            ))}
          </Card>
        ))}
      </section>
      {failure && (
        <p role="alert" className="text-[12px] font-medium leading-[1.5] text-danger">
          {failure}
        </p>
      )}
      <div className="flex gap-3">
        <Button type="submit" variant="primary" icon="check" disabled={!dirty || !valid || busy}>
          Save Changes
        </Button>
        {dirty && (
          <Button
            variant="secondary"
            disabled={busy}
            onClick={() => {
              setForm(toForm(settings));
              setFailure("");
            }}
          >
            Discard
          </Button>
        )}
      </div>
      {toast}
    </form>
  );
}
