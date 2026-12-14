import { useEffect, useState } from "react";
import * as api from "./api";
import { Heading, PasswordField, PasswordStrength, PrimaryButton, PrimaryLink, TextField, isStrongPassword } from "./authKit";

const EMAIL_KEY = "brancheye.email";
const invalidEmail = "Please enter a valid work email like name@company.com.";
const isEmail = (value) => /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/.test(value);

export function LoginScreen({ onSignedIn, onForgot }) {
  const [email, setEmail] = useState(() => localStorage.getItem(EMAIL_KEY) ?? "");
  const [password, setPassword] = useState("");
  // The API always ends the session with the browser, so this only remembers the email.
  const [remember, setRemember] = useState(() => localStorage.getItem(EMAIL_KEY) !== null);
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState({});

  async function submit(event) {
    event.preventDefault();
    const address = email.trim();
    const found = {
      email: isEmail(address) ? undefined : invalidEmail,
      password: password ? undefined : "Enter your password.",
    };
    setErrors(found);
    if (found.email || found.password) return;

    setBusy(true);
    try {
      const user = await api.login(address, password);
      if (remember) localStorage.setItem(EMAIL_KEY, address);
      else localStorage.removeItem(EMAIL_KEY);
      onSignedIn(user);
    } catch (error) {
      // The API never says which of the two is wrong, so nobody can find out who has an account.
      setErrors(
        error.code === "invalid_credentials"
          ? { both: true, password: "Incorrect email or password. Please try again or reset it below." }
          : { form: error.message },
      );
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6">
      <Heading title="Welcome back">Log in to manage your branches, sales, and team.</Heading>
      <fieldset disabled={busy} className={`flex flex-col gap-4 ${busy ? "opacity-60" : ""}`}>
        <TextField label="Work Email" icon="mail" type="email" autoComplete="username" placeholder="name@company.com" value={email} onChange={(event) => setEmail(event.target.value)} error={errors.email} invalid={Boolean(errors.email || errors.both)} />
        <div className="flex flex-col gap-1.5">
          <PasswordField label="Password" autoComplete="current-password" placeholder="Enter your password" value={password} onChange={(event) => setPassword(event.target.value)} error={errors.password} />
          <div className="flex h-6 items-center justify-between text-sm">
            <label className="flex cursor-pointer items-center gap-2 px-0.5 text-subtle">
              <input type="checkbox" checked={remember} onChange={(event) => setRemember(event.target.checked)} className="size-5 appearance-none rounded-[5px] border border-line bg-center checked:border-0 checked:bg-[image:var(--checkbox)]" style={{ "--checkbox": 'url("/figma/auth/checkbox.svg")' }} />
              Remember me
            </label>
            <button type="button" onClick={() => onForgot(email.trim())} className="font-medium text-secondary">
              Forgot password?
            </button>
          </div>
        </div>
      </fieldset>
      <FormError>{errors.form}</FormError>
      <PrimaryButton busy={busy} busyLabel="Logging you in">
        Log In
      </PrimaryButton>
    </form>
  );
}

export function ForgotPasswordScreen({ initialEmail, onSent, onBack }) {
  const [email, setEmail] = useState(initialEmail);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event) {
    event.preventDefault();
    const address = email.trim();
    if (!isEmail(address)) {
      setError(invalidEmail);
      return;
    }
    setError("");
    setBusy(true);
    try {
      await api.forgotPassword(address);
      onSent(address);
    } catch (failure) {
      setError(failure.message);
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="flex min-h-[349px] flex-col justify-between gap-6">
      <div className="flex flex-col gap-6">
        <BackToLogin onClick={onBack} />
        <Heading title="Forgot your password?">Enter your work email and we'll send you a secure link to reset your password.</Heading>
        <TextField label="Work Email" icon="mail" type="email" autoComplete="username" placeholder="name@company.com" value={email} onChange={(event) => setEmail(event.target.value)} error={error} />
      </div>
      <PrimaryButton busy={busy}>Send Reset Link</PrimaryButton>
    </form>
  );
}

const RESEND_SECONDS = 59; // shown as 00:59

export function CheckEmailScreen({ email, onEdit, onBack }) {
  const [seconds, setSeconds] = useState(RESEND_SECONDS);
  const [error, setError] = useState("");

  useEffect(() => {
    if (seconds === 0) return undefined;
    const timer = setTimeout(() => setSeconds(seconds - 1), 1000);
    return () => clearTimeout(timer);
  }, [seconds]);

  async function resend() {
    setError("");
    setSeconds(RESEND_SECONDS);
    try {
      await api.forgotPassword(email);
    } catch (failure) {
      setError(failure.message);
      setSeconds(0);
    }
  }

  return (
    <div className="flex min-h-[301px] flex-col gap-6">
      <BackToLogin onClick={onBack} />
      <div className="flex flex-col gap-1.5">
        <h1 className="text-[24px] font-semibold leading-[1.5]">We sent a reset link to your email</h1>
        <div className="text-sm leading-[1.5] text-subtle">
          <p className="mb-1 flex flex-wrap items-center gap-x-2">
            <span className="min-w-0 break-words">
              Check <strong className="font-semibold text-ink">{email}</strong>
            </span>
            <button type="button" onClick={onEdit} className="inline-flex items-center gap-1 text-[12px] font-medium text-secondary">
              <img src="/figma/auth/edit.svg" alt="" className="size-[18px]" />
              Edit email
            </button>
          </p>
          <p>and click the link inside to create a new password.</p>
          <p>Don't forget to check your spam folder.</p>
        </div>
      </div>
      <div className="flex flex-col gap-4">
        <PrimaryLink href="mailto:">
          Open Email App
          <img src="/figma/auth/external-link.svg" alt="" className="size-[22px]" />
        </PrimaryLink>
        <p className="text-sm font-medium leading-[1.5] text-subtle">
          Didn't get the email?{" "}
          {seconds > 0 ? (
            <span className="text-[#BCBCBC]">Resend link in 00:{String(seconds).padStart(2, "0")}</span>
          ) : (
            <button type="button" onClick={resend} className="text-secondary">
              Resend link
            </button>
          )}
        </p>
        <FormError>{error}</FormError>
      </div>
    </div>
  );
}

// One form for the three ways to set a password: a reset link, an invitation link, and replacing a
// temporary password (askCurrent). onSubmit gets (newPassword, currentPassword) and throws ApiError.
export function NewPasswordScreen({ title, subtitle, submitLabel, askCurrent = false, onSubmit, footer }) {
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [errors, setErrors] = useState({});
  const ready = isStrongPassword(password) && confirm && (current || !askCurrent);

  async function submit(event) {
    event.preventDefault();
    if (password !== confirm) {
      setErrors({ confirm: "Passwords do not match. Please re-enter to confirm." });
      return;
    }
    setErrors({});
    setBusy(true);
    try {
      await onSubmit(password, current);
    } catch (error) {
      if (error.code === "wrong_password") setErrors({ current: error.message });
      else if (error.code === "password_rejected") setErrors({ password: [error.message, ...error.details].join(" ") });
      else setErrors({ form: error.message });
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-6">
      <Heading title={title}>{subtitle}</Heading>
      <fieldset disabled={busy} className={`flex flex-col gap-4 ${busy ? "opacity-60" : ""}`}>
        {askCurrent && <PasswordField label="Current Password" autoComplete="current-password" placeholder="Enter your current password" value={current} onChange={(event) => setCurrent(event.target.value)} error={errors.current} />}
        <PasswordField label="Create Password" autoComplete="new-password" placeholder="Enter your password" value={password} onChange={(event) => setPassword(event.target.value)} error={errors.password} />
        <PasswordStrength value={password} />
        <PasswordField label="Confirm Password" autoComplete="new-password" placeholder="Re-enter your password" value={confirm} onChange={(event) => setConfirm(event.target.value)} error={errors.confirm} />
      </fieldset>
      <FormError>{errors.form}</FormError>
      <PrimaryButton busy={busy} disabled={!ready}>
        {submitLabel}
      </PrimaryButton>
      {footer}
    </form>
  );
}

// Success after a reset or an invitation, and the broken-link and no-connection messages.
export function MessageScreen({ success = false, title, children, action, onAction }) {
  return (
    <div className={`flex flex-col gap-6 ${success ? "min-h-[301px]" : ""}`}>
      {success && (
        <span className="grid size-16 place-items-center rounded-full bg-[#EDFAED]">
          <img src="/figma/auth/check-circle.svg" alt="" className="size-8" />
        </span>
      )}
      <Heading title={title}>{children}</Heading>
      <PrimaryButton type="button" onClick={onAction}>
        {action}
      </PrimaryButton>
    </div>
  );
}

export function BackToLogin({ onClick }) {
  return (
    <button type="button" onClick={onClick} className="flex h-6 items-center self-start text-sm font-medium text-secondary">
      <span className="flex w-6">
        <img src="/figma/auth/arrow-left.svg" alt="" className="size-[13px]" />
      </span>
      Back to Log In
    </button>
  );
}

function FormError({ children }) {
  if (!children) return null;
  return (
    <p role="alert" className="text-[12px] leading-[1.5] text-danger">
      {children}
    </p>
  );
}
