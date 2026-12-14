import { useId, useState } from "react";
import { Icon } from "../components/kit";

// Shared pieces of the Figma "Authentication" section: the two-half page,
// input boxes, the main button and the password strength meter.

export function AuthLayout({ children }) {
  return (
    <div className="flex min-h-screen bg-[#F8F6F6] text-ink">
      <div className="flex min-h-screen w-full flex-col items-center justify-between gap-10 bg-white/80 px-5 py-8 sm:px-12 lg:w-1/2">
        <header className="flex w-full items-center justify-between">
          <div className="flex h-11 items-center gap-2">
            <img src="/figma/logo.png" alt="" className="size-8 shrink-0 rounded-full object-cover" />
            <p className="pl-1 text-[22px] font-semibold leading-[1.5]">
              <span className="text-primary">Branch</span>
              <span className="text-secondary">Eye</span>
            </p>
          </div>
          {/* Off until the app has Arabic (docs/MILESTONES.md, M1). */}
          <button type="button" disabled title="Arabic is coming soon" className="flex h-11 items-center gap-1.5 rounded-full border border-line bg-white/80 px-3 text-[12px] font-medium text-primary">
            <img src="/figma/auth/globe.svg" alt="" className="size-4" />
            <span lang="ar">العربية</span>
          </button>
        </header>
        <main className="w-full max-w-[440px]">{children}</main>
        <footer className="text-center text-[12px] leading-[1.5] text-subtle">© 2026 BranchEye · Multi-Branch Operations Platform</footer>
      </div>
      <BrandPanel />
    </div>
  );
}

// The 720 × 1024 Figma frame, scaled to cover its half of the page. Sizes are shares of the frame's width (cqw).
function BrandPanel() {
  return (
    <aside className="sticky top-0 hidden h-screen w-1/2 overflow-hidden rounded-tl-[50px] bg-[#F8F6F6] [container-type:size] lg:block">
      <div className="absolute left-1/2 top-1/2 aspect-[720/1024] w-[max(100cqw,70.3125cqh)] -translate-x-1/2 -translate-y-1/2 [container-type:inline-size]">
        {/* A CSS background, not <img>: phones hide this panel and shouldn't download its 565 KB. */}
        <div style={{ backgroundImage: 'url("/figma/auth/background.svg")' }} className="absolute left-[-0.56%] top-0 h-full w-[100.56%] -scale-x-100 bg-[length:100%_100%]" />
        <img src="/figma/auth/glow.svg" alt="" className="absolute left-1/2 top-1/2 w-[159.08%] max-w-none -translate-x-[48.45%] -translate-y-1/2 rotate-[2.13deg]" />
        <img src="/figma/auth/illustration.svg" alt="" className="absolute left-[12.917%] top-[54.346%] w-[74.167%] max-w-none" />
        <div className="absolute left-[17.64%] top-[23.633%] flex w-[63.47%] flex-col gap-[1.111cqw] text-center">
          <p className="text-[3.889cqw] font-semibold leading-[1.5] text-primary">All branches. One view.</p>
          <p className="bg-[linear-gradient(179.378deg,#173046_45.141%,rgba(23,48,70,0.2)_142%)] bg-clip-text py-[0.625cqw] text-[2.222cqw] font-medium leading-[1.5] text-transparent">
            Your command center for multi-branch operations, digital workflows, and AI-backed decisions.
          </p>
        </div>
      </div>
    </aside>
  );
}

export function Heading({ title, children }) {
  return (
    <div className="flex flex-col gap-1">
      <h1 className="text-[24px] font-semibold leading-[1.5] text-ink">{title}</h1>
      <p className="text-sm leading-[1.5] text-subtle">{children}</p>
    </div>
  );
}

// invalid: red border without a message of its own (the message is on another field).
export function TextField({ label, icon, error, invalid = Boolean(error), trailing, ...input }) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-sm font-medium leading-[1.5] text-ink">
        {label}
      </label>
      <div className={`flex h-12 items-center gap-2 rounded-xl border bg-white/80 px-3 ${invalid ? "border-danger" : "border-line focus-within:border-secondary"}`}>
        <img src={`/figma/auth/${icon}.svg`} alt="" className="size-6 shrink-0" />
        <input
          id={id}
          aria-invalid={invalid}
          aria-describedby={error ? `${id}-error` : undefined}
          className="h-full min-w-0 flex-1 bg-transparent text-[16px] font-medium text-ink outline-none placeholder:text-subtle"
          {...input}
        />
        {trailing}
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="text-[12px] leading-[1.5] text-danger">
          {error}
        </p>
      )}
    </div>
  );
}

export function PasswordField(props) {
  const [visible, setVisible] = useState(false);
  return (
    <TextField
      icon="lock"
      type={visible ? "text" : "password"}
      trailing={
        <button type="button" onClick={() => setVisible((value) => !value)} aria-label={visible ? "Hide password" : "Show password"} className="shrink-0 rounded-md text-[#565656]">
          {visible ? <Icon name="eye" className="size-6" stroke={1.5} /> : <img src="/figma/auth/eye-off.svg" alt="" className="size-6" />}
        </button>
      }
      {...props}
    />
  );
}

const buttonClass = "flex h-12 w-full items-center justify-center gap-2 rounded-xl bg-primary text-[18px] font-semibold leading-[1.5] text-[#E9E9E9] hover:bg-primary-hover";

// busyLabel: shown with a spinner while the request runs.
export function PrimaryButton({ children, busy = false, busyLabel = children, disabled = false, ...rest }) {
  return (
    <button
      type="submit"
      disabled={disabled || busy}
      className={`${buttonClass} ${busy ? "opacity-80" : "disabled:bg-[#DCE0E3] disabled:text-[#BCBCBC]"}`}
      {...rest}
    >
      {busy && <Icon name="loader-circle" className="size-5 animate-spin" stroke={2} />}
      {busy ? busyLabel : children}
    </button>
  );
}

export function PrimaryLink({ children, ...rest }) {
  return (
    <a className={buttonClass} {...rest}>
      {children}
    </a>
  );
}

// Figma says 8 characters, but the API refuses anything under 10 (AuthServiceCollectionExtensions.cs).
export const MIN_PASSWORD_LENGTH = 10;

const passwordRules = [
  { label: `At least ${MIN_PASSWORD_LENGTH} characters`, test: (value) => value.length >= MIN_PASSWORD_LENGTH },
  { label: "1 uppercase letter (A–Z)", test: (value) => /[A-Z]/.test(value) },
  { label: "1 number (0–9)", test: (value) => /[0-9]/.test(value) },
  { label: "1 symbol (!@#$)", test: (value) => /[^\p{L}\p{N}\s]/u.test(value) },
];

export const isStrongPassword = (value) => passwordRules.every((rule) => rule.test(value));

export function PasswordStrength({ value }) {
  const met = passwordRules.filter((rule) => rule.test(value)).length;
  return (
    <div className="flex flex-col gap-2.5 text-[12px] leading-[1.5]">
      <div className="flex items-center justify-between font-medium">
        <p>Password strength</p>
        <p className={met ? "text-[#39A23D]" : "text-subtle"}>
          {met} of {passwordRules.length} requirements met
        </p>
      </div>
      <div className="flex gap-1.5" aria-hidden="true">
        {passwordRules.map((rule, index) => (
          <span key={rule.label} className={`h-1.5 flex-1 rounded-full ${index < met ? "bg-[#39A23D]" : "bg-line"}`} />
        ))}
      </div>
      <ul className="flex flex-col gap-1.5">
        {passwordRules.map((rule) => {
          const ok = rule.test(value);
          return (
            <li key={rule.label} className={`flex items-center gap-1.5 ${ok ? "text-ink" : "text-subtle"}`}>
              <span aria-hidden="true" className={`size-2 rounded-full ${ok ? "bg-[#39A23D]" : "bg-line"}`} />
              {rule.label}
              <span className="sr-only">{ok ? "(met)" : "(not met)"}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
