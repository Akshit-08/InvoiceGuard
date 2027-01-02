import { useEffect, useState, type FormEvent } from "react";

import {
  Navigate,
  Route,
  Routes,
  Link,
  useNavigate,
  useParams,
} from "react-router-dom";
import { createClient, type Session } from "@supabase/supabase-js";
import {
  ArrowRight,
  Building2,
  ChevronRight,
  Layers,
  LogOut,
  Eye,
  EyeOff,
} from "lucide-react";
import "@fontsource-variable/inter";
import "./style.css";
import { lazy, Suspense } from "react";
import { ProcessingProvider } from "./WorkerAvailability";
import { loadWorkspace, type Workspace } from "./workspaces";

const Documents = lazy(async () => ({
  default: (await import("./Documents")).Documents,
}));
const Review = lazy(() => import("./Review"));
const Policies = lazy(async () => ({
  default: (await import("./Policies")).Policies,
}));
const Procurement = lazy(async () => ({
  default: (await import("./Procurement")).Procurement,
}));
const url = import.meta.env.VITE_SUPABASE_URL;
const key = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY;
const configured =
  /^https:\/\/[a-z0-9]{20}\.supabase\.co$/.test(url) &&
  key?.startsWith("sb_publishable_");
const client = configured
  ? createClient(url, key, {
      auth: {
        flowType: "pkce",
        persistSession: true,
        autoRefreshToken: true,
        detectSessionInUrl: true,
      },
    })
  : null;
const callbackError = /[?#&]error=/.test(location.href);
const redirect = (path: string) => location.origin + path;

export default function App() {
  const [session, setSession] = useState<Session | null | undefined>(undefined);
  const [error, setError] = useState(
    callbackError ? "This link is invalid or expired. Request a new one." : "",
  );
  const nav = useNavigate();
  useEffect(() => {
    if (!client) return;
    const { data } = client.auth.onAuthStateChange((event, next) => {
      setSession(next);
      if (event === "PASSWORD_RECOVERY") nav("/reset", { replace: true });
      if (event === "SIGNED_OUT") nav("/login", { replace: true });
    });
    return () => data.subscription.unsubscribe();
  }, [nav]);
  async function logout() {
    const result = await client!.auth.signOut({ scope: "local" });
    if (result.error)
      setError("Sign out failed. Check your connection and try again.");
    else setError("");
  }
  return (
    <main>
      <header>
        <Link to="/" className="brand">
          <Layers size={28} />
          LedgerFlow
        </Link>
        <a className="demo-link" href="/demo/">Explore demo</a>
        {session && (
          <button className="text" onClick={logout}>
            <LogOut size={16} />
            Sign out
          </button>
        )}
      </header>
      <section>
        {error && <p role="alert">{error}</p>}
        {!client ? (
          <p role="alert">
            Missing public Supabase settings. Check the LedgerFlow environment
            file.
          </p>
        ) : session === undefined ? (
          <p role="status">Restoring session…</p>
        ) : (
          <Routes>
            <Route
              path="/reset"
              element={
                session ? (
                  <AuthForm mode="reset" />
                ) : (
                  <Navigate to="/forgot" replace />
                )
              }
            />
            <Route
              path="/confirmed"
              element={<Navigate to={session ? "/" : "/login"} replace />}
            />
            {session ? (
              <>
                <Route
                  path="/"
                  element={
                    <Workspaces session={session} key={session.user.id} />
                  }
                />
                <Route
                  path="/workspace/:id"
                  element={
                    <Workspaces session={session} key={session.user.id} />
                  }
                />
                <Route path="*" element={<Navigate to="/" replace />} />
              </>
            ) : (
              <>
                {(["login", "signup", "forgot"] as const).map((mode) => (
                  <Route
                    key={mode}
                    path={"/" + mode}
                    element={<AuthForm key={mode} mode={mode} />}
                  />
                ))}
                <Route path="*" element={<Navigate to="/login" replace />} />
              </>
            )}
          </Routes>
        )}
      </section>
      <footer>
        InvoiceGuard flags anomalies for human review. It does not determine
        fraud.
      </footer>
    </main>
  );
}

const copy = {
  login: ["Welcome back", "Sign in to your LedgerFlow workspace.", "Sign in"],
  signup: [
    "Create account",
    "Your administrator grants workspace access separately.",
    "Create account",
  ],
  forgot: [
    "Reset password",
    "Open the email link in this browser to continue.",
    "Send reset link",
  ],
  reset: ["New password", "Use at least 12 characters.", "Save password"],
};
function AuthForm({ mode }: { mode: keyof typeof copy }) {
  const [busy, setBusy] = useState(false);
  const [visible, show] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const nav = useNavigate();
  const [title, subtitle, action] = copy[mode];
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !client) return;
    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");
    setBusy(true);
    setError("");
    try {
      const auth = client.auth;
      if (mode === "reset") {
        if (password !== form.get("repeat")) {
          setError("The passwords do not match.");
          return;
        }
        const result = await auth.updateUser({ password });
        if (result.error) throw result.error;
        setNotice("Password updated. Continue to your workspaces.");
      } else if (mode === "login") {
        const result = await auth.signInWithPassword({ email, password });
        if (result.error) throw result.error;
        nav("/", { replace: true });
      } else if (mode === "signup") {
        const result = await auth.signUp({
          email,
          password,
          options: { emailRedirectTo: redirect("/confirmed") },
        });
        if (result.error) throw result.error;
        if (!result.data.session)
          setNotice(
            "Check your email for a confirmation link. Open it in this browser.",
          );
      } else {
        const result = await auth.resetPasswordForEmail(email, {
          redirectTo: redirect("/reset"),
        });
        if (result.error) throw result.error;
        setNotice(
          "If the address is registered, a reset link will arrive shortly. Open it in this browser.",
        );
      }
    } catch (err) {
      const status = (err as { status?: number })?.status;
      setError(
        status === 429
          ? "Too many attempts. Wait a few minutes and retry."
          : mode === "login"
            ? "Sign-in failed. Check your email, password and email confirmation."
            : "Request failed. Check your connection and details, then try again.",
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <h1>{title}</h1>
      {notice ? (
        <>
          <p role="status">{notice}</p>
          <Link className="primary" to={mode === "reset" ? "/" : "/login"}>
            Continue <ArrowRight size={18} />
          </Link>
        </>
      ) : (
        <>
          <p>{subtitle}</p>
          <form onSubmit={submit}>
            {mode !== "reset" && (
              <label>
                Email address
                <input
                  name="email"
                  type="email"
                  autoComplete="email"
                  placeholder="you@company.com"
                  required
                />
              </label>
            )}
            {mode !== "forgot" && (
              <label>
                Password
                <div className="field">
                  <input
                    name="password"
                    type={visible ? "text" : "password"}
                    autoComplete={
                      mode === "login" ? "current-password" : "new-password"
                    }
                    minLength={mode === "login" ? 1 : 12}
                    required
                  />
                  <button
                    className="eye"
                    type="button"
                    aria-label={visible ? "Hide password" : "Show password"}
                    onClick={() => show(!visible)}
                  >
                    {visible ? <Eye size={18} /> : <EyeOff size={18} />}
                  </button>
                </div>
              </label>
            )}
            {mode === "signup" && <small>Use at least 12 characters.</small>}
            {mode === "reset" && (
              <label>
                Confirm password
                <input
                  type="password"
                  name="repeat"
                  autoComplete="new-password"
                  required
                />
              </label>
            )}
            {mode === "login" && (
              <Link className="forgot" to="/forgot">
                Forgot password?
              </Link>
            )}
            {error && <p role="alert">{error}</p>}
            <button className="primary" disabled={busy}>
              {busy ? "Please wait…" : action}
              <ArrowRight size={18} />
            </button>
          </form>
          <div className="alternate">
            {mode === "login" ? (
              <>
                New to LedgerFlow? <Link to="/signup">Create account</Link>
              </>
            ) : (
              mode !== "reset" && <Link to="/login">Back to sign in</Link>
            )}
          </div>
        </>
      )}
    </>
  );
}

function Workspaces({ session }: { session: Session }) {
  const { id } = useParams();
  return (
    <Access
      key={(id ?? "list") + session.expires_at}
      id={id}
      session={session}
    />
  );
}
function AuditDownload({ id, token }: { id: string; token: string }) {
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  async function download() {
    setBusy(true);
    setFailed(false);
    try {
      const response = await fetch("/api/v2/orgs/" + id + "/audit.csv", {
        headers: { Authorization: "Bearer " + token },
        signal: AbortSignal.timeout(20000),
        cache: "no-store",
        redirect: "error",
      });
      if (
        !response.ok ||
        !response.headers.get("content-type")?.startsWith("text/csv")
      )
        throw new Error();
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await response.blob());
      link.download = "ledgerflow-audit.csv";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    } catch {
      setFailed(true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <button disabled={busy} onClick={() => void download()}>
        {busy ? "Preparing history…" : "Download audit CSV"}
      </button>
      {failed && (
        <p role="alert">
          Audit export failed. Refresh your workspace and try again.
        </p>
      )}
    </>
  );
}
function Access({ session, id }: { session: Session; id?: string }) {
  const [items, setItems] = useState<Workspace[]>();
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();

    loadWorkspace(session.access_token, id, controller.signal)
      .then((rows) => {
        if (!controller.signal.aborted) setItems(rows);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted)
          setError(err instanceof Error ? err.message : "Unable to connect.");
      });
    return () => controller.abort();
  }, [session.access_token, id, retry]);
  return (
    <>
      <span className="tag">Workspace access</span>
      <h1>
        {items && id ? items[0].name : id ? "Workspace" : "Your workspaces"}
      </h1>
      <p>{session.user.email}</p>
      {error ? (
        <p role="alert">{error}</p>
      ) : !items ? (
        <p role="status">Checking access…</p>
      ) : id ? (
        <ProcessingProvider
          key={id + session.user.id}
          org={id}
          token={session.access_token}
          enabled={items[0].permissions?.includes("documents.read") ?? false}
        >
          <h2>Your roles</h2>
          <p>{items[0].roles?.join(", ")}</p>
          <h2>Permissions</h2>
          <p>{items[0].permissions?.join(", ")}</p>
          {items[0].permissions?.includes("members.audit") && (
            <AuditDownload id={id} token={session.access_token} />
          )}
          {items[0].roles?.some((role) =>
            ["accountant", "auditor", "manager", "finance_head"].includes(role),
          ) && (
            <Suspense fallback={<p>Loading invoice review...</p>}>
              <Review
                key={id + session.user.id}
                base={"/api/v2/orgs/" + id}
                roles={items[0].roles}
                token={session.access_token}
              />
            </Suspense>
          )}
          {items[0].permissions?.includes("policies.read") && (
            <Suspense fallback={<p role="status">Loading policies...</p>}>
              <Policies
                key={id + session.user.id}
                org={id}
                user={session.user.id}
                token={session.access_token}
                permissions={items[0].permissions}
              />
            </Suspense>
          )}
          <Suspense fallback={<p role="status">Loading procurement…</p>}>
            <Procurement
              key={"records" + id}
              org={id}
              user={session.user.id}
              token={session.access_token}
              permissions={items[0].permissions ?? []}
            />
          </Suspense>
          {items[0].permissions?.includes("documents.read") && (
            <Suspense
              fallback={<p role="status">Loading private documents…</p>}
            >
              <Documents
                key={id}
                org={id}
                token={session.access_token}
                canUpload={items[0].permissions.includes("documents.upload")}
              />
            </Suspense>
          )}
        </ProcessingProvider>
      ) : items.length ? (
        items.map((item) => (
          <Link
            className="workspace"
            to={"/workspace/" + item.id}
            key={item.id}
          >
            <Building2 size={20} />
            {item.name}
            <ChevronRight size={18} />
          </Link>
        ))
      ) : (
        <p>
          No active workspaces. Ask your administrator to add your account, then
          refresh.
        </p>
      )}
      {(error || items?.length === 0) && (
        <button
          className="text"
          onClick={() => {
            setError("");
            setItems(undefined);
            setRetry((n) => n + 1);
          }}
        >
          Refresh access
        </button>
      )}
      {id && (
        <Link className="primary" to="/">
          All workspaces <ArrowRight size={18} />
        </Link>
      )}
    </>
  );
}
