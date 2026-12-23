import { useCallback, useEffect, useState } from "react";
import { getCompany, messageOf, updateCompany } from "../auth/api";
import { Button, Card, Field, InfoRows, inputClass, useToast } from "./kit";

// The company's profile, from the API (backend/README.md, "Company profile"). Not in Figma yet.

const months = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

const countryNames = new Intl.DisplayNames(["en"], { type: "region" });

// What the form edits; the API returns null for an empty VAT number or phone.
const toForm = (company) => ({
  name: company.name,
  vatNumber: company.vatNumber ?? "",
  ownerName: company.ownerName ?? "",
  ownerEmail: company.ownerEmail ?? "",
  ownerPhone: company.ownerPhone ?? "",
  fiscalYearStartMonth: company.fiscalYearStartMonth,
});

export default function CompanyView({ onSaved }) {
  const [company, setCompany] = useState(null); // null until loaded
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState("");
  const [toast, showToast] = useToast();

  const show = useCallback((value) => {
    setCompany(value);
    setForm(toForm(value));
  }, []);

  const load = useCallback(() => {
    setFailure("");
    getCompany().then(show, (error) => setFailure(messageOf(error)));
  }, [show]);

  useEffect(load, [load]);

  if (!company) {
    return (
      <Card>
        {failure ? (
          <div role="alert" className="flex flex-col items-center gap-4 py-10 text-center text-sm text-subtle">
            <p>{failure}</p>
            <Button onClick={load}>Try Again</Button>
          </div>
        ) : (
          <p role="status" className="py-10 text-center text-sm text-muted">
            Loading company...
          </p>
        )}
      </Card>
    );
  }

  const set = (key) => (event) => setForm((current) => ({ ...current, [key]: event.target.value }));
  const vat = form.vatNumber.trim();
  const vatOk = company.country !== "SA" || !vat || /^3\d{13}3$/.test(vat);
  const emailOk = /^[^\s@]+@[^\s@]+$/.test(form.ownerEmail.trim());
  const dirty = JSON.stringify(form) !== JSON.stringify(toForm(company));
  const valid = form.name.trim() && form.ownerName.trim() && emailOk && vatOk;

  async function save(event) {
    event.preventDefault();
    if (!dirty || !valid || busy) return;
    setFailure("");
    setBusy(true);
    try {
      const updated = await updateCompany(form);
      show(updated);
      onSaved(updated);
      showToast("Company profile saved");
    } catch (error) {
      setFailure(messageOf(error));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-6">
      <section className="grid grid-cols-1 items-start gap-6 xl:grid-cols-[1.6fr_1fr]">
        <div className="flex min-w-0 flex-col gap-6">
          <Card title="Company Details" bodyClassName="flex flex-col gap-4">
            <Field label="Company Name" hint={form.name.trim() ? undefined : "Enter a company name"}>
              <input value={form.name} onChange={set("name")} maxLength={200} className={inputClass} />
            </Field>
            <Field label="VAT Number (optional)" hint={vatOk ? undefined : "A Saudi VAT number has 15 digits, and starts and ends with 3"}>
              <input value={form.vatNumber} onChange={set("vatNumber")} inputMode="numeric" className={inputClass} />
            </Field>
            <Field label="Fiscal Year Starts In">
              <select value={form.fiscalYearStartMonth} onChange={(event) => setForm((current) => ({ ...current, fiscalYearStartMonth: Number(event.target.value) }))} className={inputClass}>
                {months.map((month, index) => (
                  <option key={month} value={index + 1}>
                    {month}
                  </option>
                ))}
              </select>
            </Field>
          </Card>
          <Card title="Owner" subtitle="Contact details only. This doesn't change who can sign in." bodyClassName="flex flex-col gap-4">
            <Field label="Full Name" hint={form.ownerName.trim() ? undefined : "Enter the owner's name"}>
              <input value={form.ownerName} onChange={set("ownerName")} className={inputClass} />
            </Field>
            <Field label="Email" hint={emailOk ? undefined : "Enter a valid email address"}>
              <input type="email" value={form.ownerEmail} onChange={set("ownerEmail")} className={inputClass} />
            </Field>
            <Field label="Phone (optional)">
              <input type="tel" value={form.ownerPhone} onChange={set("ownerPhone")} className={inputClass} />
            </Field>
          </Card>
        </div>
        <Card title="Region" subtitle="These can't be changed, because past figures depend on them.">
          <InfoRows
            rows={[
              ["Country", countryNames.of(company.country)],
              ["Currency", company.currency],
              ["Time Zone", company.timeZone],
            ]}
          />
        </Card>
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
              setForm(toForm(company));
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
