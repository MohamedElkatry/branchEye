import { useCallback, useEffect, useState } from "react";
import App from "../App";
import { BranchesProvider } from "../branches";
import * as api from "./api";
import { AuthLayout } from "./authKit";
import { BackToLogin, CheckEmailScreen, ForgotPasswordScreen, LoginScreen, MessageScreen, NewPasswordScreen } from "./screens";

// The GitHub Pages demo has no API behind it, so it opens straight into the mock dashboard (vite.config.js).
const demoUser = __DEMO_WITHOUT_API__ ? { fullName: "Mohammed Al-Qahtani" } : null;

// The emailed links are the only pages with an address of their own.
const base = import.meta.env.BASE_URL;
const linkPages = {
  [`${base}set-password`]: {
    title: "Create a new password",
    subtitle: "Choose a strong password to keep your branches and data safe.",
    submitLabel: "Save and Update",
  },
  // The API sends invitations to /set-password too for now; this is the Figma invitation page for when it stops.
  [`${base}accept-invitation`]: {
    title: "Accept your invitation",
    subtitle: "You've been invited to join your team on BranchEye. Create a password to activate your account.",
    submitLabel: "Activate My Account",
  },
};

// Leaves the link's page for good: a fresh load, so the token is gone from memory too.
const goHome = () => window.location.replace(base);

export default function AuthGate() {
  const linkPage = linkPages[window.location.pathname.replace(/\/$/, "")];
  if (linkPage) {
    return (
      <AuthLayout>
        <LinkPage page={linkPage} />
      </AuthLayout>
    );
  }
  if (demoUser) {
    return (
      <BranchesProvider>
        <App user={demoUser} />
      </BranchesProvider>
    );
  }
  return <Session />;
}

// Signed in or not, from GET /api/auth/me.
function Session() {
  const [user, setUser] = useState(null);
  const [status, setStatus] = useState("loading"); // loading | signed-out | signed-in | failed
  const [screen, setScreen] = useState("login"); // login | forgot | check-email
  const [email, setEmail] = useState("");

  const signedIn = useCallback((value) => {
    setUser(value);
    setStatus("signed-in");
  }, []);

  const load = useCallback(() => {
    setStatus("loading");
    api.getMe().then(signedIn, (error) => setStatus(error.status === 401 ? "signed-out" : "failed"));
  }, [signedIn]);

  useEffect(load, [load]);

  async function signOut() {
    try {
      await api.logout();
    } catch (error) {
      if (error.status !== 401) {
        setStatus("failed");
        return;
      }
    }
    setUser(null);
    setScreen("login");
    setStatus("signed-out");
  }

  if (status === "loading") return <div className="min-h-screen" role="status" aria-label="Loading BranchEye" />;
  if (status === "signed-in" && !user.mustChangePassword) {
    return (
      <BranchesProvider>
        <App user={user} onUserChange={setUser} onLogout={signOut} />
      </BranchesProvider>
    );
  }

  return (
    <AuthLayout>
      {status === "failed" ? (
        <MessageScreen title="We can't reach BranchEye" action="Try Again" onAction={load}>
          The server didn't answer. Check your connection and try again.
        </MessageScreen>
      ) : status === "signed-in" ? (
        <NewPasswordScreen
          askCurrent
          title="Create a new password"
          subtitle="You signed in with a temporary password. Choose your own to continue."
          submitLabel="Save and Update"
          onSubmit={async (password, current) => signedIn(await api.changePassword(current, password))}
          footer={<BackToLogin onClick={signOut} />}
        />
      ) : screen === "forgot" ? (
        <ForgotPasswordScreen
          initialEmail={email}
          onBack={() => setScreen("login")}
          onSent={(address) => {
            setEmail(address);
            setScreen("check-email");
          }}
        />
      ) : screen === "check-email" ? (
        <CheckEmailScreen email={email} onBack={() => setScreen("login")} onEdit={() => setScreen("forgot")} />
      ) : (
        <LoginScreen
          onSignedIn={signedIn}
          onForgot={(address) => {
            setEmail(address);
            setScreen("forgot");
          }}
        />
      )}
    </AuthLayout>
  );
}

function LinkPage({ page }) {
  const [link] = useState(() => new URLSearchParams(window.location.search));
  const [done, setDone] = useState(false);
  const email = link.get("email");
  const token = link.get("token");

  if (done) {
    return (
      <MessageScreen success title="Your password has been updated" action="Back to Log in" onAction={goHome}>
        You can now sign in to BranchEye using your new password.
      </MessageScreen>
    );
  }
  if (!email || !token) {
    return (
      <MessageScreen title="This link isn't complete" action="Back to Log in" onAction={goHome}>
        Open the link from your email again, or ask for a new one with "Forgot password?".
      </MessageScreen>
    );
  }
  return (
    <NewPasswordScreen
      {...page}
      onSubmit={async (password) => {
        await api.resetPassword(email, token, password);
        window.history.replaceState(null, "", window.location.pathname);
        setDone(true);
      }}
    />
  );
}
