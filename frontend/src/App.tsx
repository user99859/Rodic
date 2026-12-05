import { FormEvent, useEffect, useState } from "react";
import { changePassword, signupAccount } from "./api";
import { FeedbackPanel, StatsPanel } from "./components/AdminPanels";
import AdminUsersPanel from "./components/AdminUsersPanel";
import ChatPanel from "./components/ChatPanel";
import DocumentsPanel from "./components/DocumentsPanel";
import PdfViewerPane from "./components/PdfViewerPane";
import { ActivePdfTarget, UserInfo } from "./types";

type ActiveTab = "chat" | "documents" | "feedback" | "stats" | "users";
type Theme = "light" | "dark";

const SESSION_KEY = "rodicrag_session_v1";
const THEME_KEY = "rodicrag_theme_v1";

interface SavedSession {
  user: UserInfo;
  token: string;
  tab: ActiveTab;
  pdfTarget: ActivePdfTarget | null;
}

function loadSavedSession(): SavedSession | null {
  try {
    const raw = sessionStorage.getItem(SESSION_KEY);
    if (!raw) return null;
    return JSON.parse(raw) as SavedSession;
  } catch {
    return null;
  }
}

function loadInitialTheme(): Theme {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "dark" || saved === "light") return saved;
    if (window.matchMedia?.("(prefers-color-scheme: dark)").matches) return "dark";
  } catch {
    // ignore storage errors
  }
  return "light";
}

function ThemeToggle({
  theme,
  onToggle,
}: {
  theme: Theme;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
      title={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
      className="btn-secondary min-w-[44px] min-h-[44px] md:min-h-[38px] md:min-w-[38px] px-2.5"
    >
      {theme === "dark" ? (
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <circle cx="12" cy="12" r="5" />
          <line x1="12" y1="1" x2="12" y2="3" />
          <line x1="12" y1="21" x2="12" y2="23" />
          <line x1="4.22" y1="4.22" x2="5.64" y2="5.64" />
          <line x1="18.36" y1="18.36" x2="19.78" y2="19.78" />
          <line x1="1" y1="12" x2="3" y2="12" />
          <line x1="21" y1="12" x2="23" y2="12" />
          <line x1="4.22" y1="19.78" x2="5.64" y2="18.36" />
          <line x1="18.36" y1="5.64" x2="19.78" y2="4.22" />
        </svg>
      ) : (
        <svg
          width="18"
          height="18"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
        </svg>
      )}
    </button>
  );
}

export default function App() {
  const initial = loadSavedSession();
  const [theme, setTheme] = useState<Theme>(loadInitialTheme);
  const [health, setHealth] = useState<string>("checking...");
  const [email, setEmail] = useState<string>("eng1@demo.test");
  const [password, setPassword] = useState<string>("Demo@1234");
  const [user, setUser] = useState<UserInfo | null>(initial?.user ?? null);
  const [token, setToken] = useState<string | null>(initial?.token ?? null);
  const [error, setError] = useState<string | null>(null);
  const [signingIn, setSigningIn] = useState<boolean>(false);
  const [authMode, setAuthMode] = useState<"login" | "signup">("login");
  const [signupFullName, setSignupFullName] = useState<string>("");
  const [signupEmail, setSignupEmail] = useState<string>("");
  const [signupPassword, setSignupPassword] = useState<string>("");
  const [signupConfirmPassword, setSignupConfirmPassword] = useState<string>("");
  const [signupSuccess, setSignupSuccess] = useState<string | null>(null);
  const [signingUp, setSigningUp] = useState<boolean>(false);
  const [currentPasswordInput, setCurrentPasswordInput] = useState<string>("");
  const [newPasswordInput, setNewPasswordInput] = useState<string>("");
  const [confirmNewPasswordInput, setConfirmNewPasswordInput] = useState<string>("");
  const [changingPassword, setChangingPassword] = useState<boolean>(false);
  const [changePwError, setChangePwError] = useState<string | null>(null);
  const [tab, setTab] = useState<ActiveTab>(initial?.tab ?? "chat");
  const [pdfTarget, setPdfTarget] = useState<ActivePdfTarget | null>(initial?.pdfTarget ?? null);
  const [drawerOpen, setDrawerOpen] = useState<boolean>(false);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      localStorage.setItem(THEME_KEY, theme);
    } catch {
      // ignore storage errors
    }
  }, [theme]);

  useEffect(() => {
    if (user && token) {
      sessionStorage.setItem(SESSION_KEY, JSON.stringify({ user, token, tab, pdfTarget }));
    } else {
      sessionStorage.removeItem(SESSION_KEY);
    }
  }, [user, token, tab, pdfTarget]);

  useEffect(() => {
    fetch("/health")
      .then((res) => (res.ok ? res.json() : Promise.reject(res.statusText)))
      .then((data) => setHealth(data.status === "ok" ? "healthy" : "unhealthy"))
      .catch(() => setHealth("unreachable"));
  }, []);

  function toggleTheme() {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }

  function switchTab(nextTab: ActiveTab) {
    setTab(nextTab);
    setDrawerOpen(false);
  }

  async function handleLogin(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSignupSuccess(null);
    setSigningIn(true);
    try {
      const res = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) {
        const errBody = await res.json().catch(() => ({}));
        setError(errBody.detail ?? `Login failed (${res.status})`);
        return;
      }
      const data = await res.json();
      setToken(data.access_token);
      setUser(data.user);
      setCurrentPasswordInput("");
      setNewPasswordInput("");
      setConfirmNewPasswordInput("");
      setChangePwError(null);
      setTab("chat");
      setPdfTarget(null);
      setDrawerOpen(false);
    } catch {
      setError("Network error while signing in. Please try again.");
    } finally {
      setSigningIn(false);
    }
  }

  async function handleSignup(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSignupSuccess(null);

    const cleanName = signupFullName.trim();
    const cleanEmail = signupEmail.trim();
    if (!cleanName) {
      setError("Full name is required.");
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
      setError("Please enter a valid email address.");
      return;
    }
    if (
      signupPassword.length < 8 ||
      !/[A-Za-z]/.test(signupPassword) ||
      !/[0-9]/.test(signupPassword)
    ) {
      setError("Password must be at least 8 characters and include a letter and a number.");
      return;
    }
    if (signupPassword !== signupConfirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSigningUp(true);
    try {
      const res = await signupAccount({
        full_name: cleanName,
        email: cleanEmail,
        password: signupPassword,
      });
      setSignupSuccess(res.message);
      setSignupFullName("");
      setSignupEmail("");
      setSignupPassword("");
      setSignupConfirmPassword("");
      setAuthMode("login");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Signup failed");
    } finally {
      setSigningUp(false);
    }
  }

  async function handleForcePasswordChange(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setChangePwError(null);
    if (
      newPasswordInput.length < 8 ||
      !/[A-Za-z]/.test(newPasswordInput) ||
      !/[0-9]/.test(newPasswordInput)
    ) {
      setChangePwError(
        "New password must be at least 8 characters and include a letter and a number."
      );
      return;
    }
    if (newPasswordInput !== confirmNewPasswordInput) {
      setChangePwError("New passwords do not match.");
      return;
    }

    setChangingPassword(true);
    try {
      const updatedUser = await changePassword(token, currentPasswordInput, newPasswordInput);
      setUser(updatedUser);
      setCurrentPasswordInput("");
      setNewPasswordInput("");
      setConfirmNewPasswordInput("");
    } catch (err) {
      setChangePwError(err instanceof Error ? err.message : "Failed to update password");
    } finally {
      setChangingPassword(false);
    }
  }

  if (!user || !token) {
    return (
      <main className="login-shell min-h-[100dvh] flex flex-col justify-center px-4 py-8 mx-auto max-w-lg w-full">
        <header className="login-header flex flex-wrap items-center justify-between gap-3 mb-5">
          <div className="min-w-0">
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
              RodicRAG
            </h1>
            <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-400">
              Project Document Assistant
            </p>
          </div>
          <div className="flex items-center gap-2">
            <span className={`badge ${health === "healthy" ? "ok" : "warn"}`}>
              API: {health}
            </span>
            <ThemeToggle theme={theme} onToggle={toggleTheme} />
          </div>
        </header>

        <section className="card">
          <div className="flex items-center justify-between gap-2 mb-4">
            <h2 className="text-lg font-bold m-0 text-slate-900 dark:text-slate-100">
              {authMode === "login" ? "Sign In" : "Create Account"}
            </h2>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setError(null);
                setSignupSuccess(null);
                setAuthMode((m) => (m === "login" ? "signup" : "login"));
              }}
            >
              {authMode === "login" ? "Create account" : "Back to sign in"}
            </button>
          </div>

          {signupSuccess && (
            <div
              role="status"
              className="mb-4 rounded-lg border border-emerald-300 bg-emerald-50 text-emerald-900 dark:bg-emerald-950/40 dark:border-emerald-800 dark:text-emerald-200 p-3 text-sm font-medium"
            >
              {signupSuccess}
            </div>
          )}

          {authMode === "login" ? (
            <>
              <form onSubmit={handleLogin} className="flex flex-col gap-4">
                <label className="field-label">
                  Email
                  <input
                    type="email"
                    className="input-field"
                    autoComplete="username"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    required
                  />
                </label>
                <label className="field-label">
                  Password
                  <input
                    type="password"
                    className="input-field"
                    autoComplete="current-password"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    required
                  />
                </label>
                <button type="submit" disabled={signingIn} className="btn-primary w-full">
                  {signingIn ? "Signing in..." : "Log in"}
                </button>
                {error && (
                  <p className="error" role="alert">
                    {error}
                  </p>
                )}
              </form>

              <div className="mt-5 pt-4 border-t border-slate-200 dark:border-slate-800">
                <p className="muted mb-2.5">Demo accounts (password: Demo@1234):</p>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {[
                    "admin@demo.test",
                    "eng1@demo.test",
                    "eng2@demo.test",
                    "head@demo.test",
                  ].map((demoEmail) => (
                    <button
                      key={demoEmail}
                      type="button"
                      className="btn-secondary w-full text-xs sm:text-sm"
                      onClick={() => {
                        setEmail(demoEmail);
                        setPassword("Demo@1234");
                      }}
                    >
                      {demoEmail}
                    </button>
                  ))}
                </div>
              </div>
            </>
          ) : (
            <form onSubmit={handleSignup} className="flex flex-col gap-4" noValidate>
              <label className="field-label">
                Full Name
                <input
                  type="text"
                  className="input-field"
                  autoComplete="name"
                  placeholder="Aarav Sharma"
                  value={signupFullName}
                  onChange={(e) => setSignupFullName(e.target.value)}
                  required
                />
              </label>
              <label className="field-label">
                Email
                <input
                  type="email"
                  className="input-field"
                  autoComplete="email"
                  placeholder="aarav@project.test"
                  value={signupEmail}
                  onChange={(e) => setSignupEmail(e.target.value)}
                  required
                />
              </label>
              <label className="field-label">
                Password
                <input
                  type="password"
                  className="input-field"
                  autoComplete="new-password"
                  placeholder="Min 8 chars with letter & number"
                  value={signupPassword}
                  onChange={(e) => setSignupPassword(e.target.value)}
                  required
                />
              </label>
              <label className="field-label">
                Confirm Password
                <input
                  type="password"
                  className="input-field"
                  autoComplete="new-password"
                  value={signupConfirmPassword}
                  onChange={(e) => setSignupConfirmPassword(e.target.value)}
                  required
                />
              </label>
              <button type="submit" disabled={signingUp} className="btn-primary w-full">
                {signingUp ? "Submitting request..." : "Request Account"}
              </button>
              {error && (
                <p className="error" role="alert">
                  {error}
                </p>
              )}
            </form>
          )}
        </section>
      </main>
    );
  }

  if (user.must_change_password) {
    return (
      <main className="min-h-[100dvh] flex flex-col justify-center px-4 py-8 mx-auto max-w-lg w-full">
        <header className="flex items-center justify-between gap-3 mb-5">
          <div>
            <h1 className="text-xl font-bold text-slate-900 dark:text-slate-100">RodicRAG</h1>
            <p className="muted text-xs m-0">{user.email}</p>
          </div>
          <div className="flex items-center gap-2">
            <ThemeToggle theme={theme} onToggle={toggleTheme} />
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setUser(null);
                setToken(null);
              }}
            >
              Sign out
            </button>
          </div>
        </header>

        <section className="card">
          <h2 className="text-lg font-bold mb-1.5 text-slate-900 dark:text-slate-100">
            Change Temporary Password
          </h2>
          <p className="muted mb-4">
            You signed in with a temporary password. Set a new password before continuing.
          </p>
          <form onSubmit={handleForcePasswordChange} className="flex flex-col gap-4">
            <label className="field-label">
              Current (Temporary) Password
              <input
                type="password"
                className="input-field"
                autoComplete="current-password"
                value={currentPasswordInput}
                onChange={(e) => setCurrentPasswordInput(e.target.value)}
                required
              />
            </label>
            <label className="field-label">
              New Password
              <input
                type="password"
                className="input-field"
                autoComplete="new-password"
                placeholder="Min 8 chars with letter & number"
                value={newPasswordInput}
                onChange={(e) => setNewPasswordInput(e.target.value)}
                required
              />
            </label>
            <label className="field-label">
              Confirm New Password
              <input
                type="password"
                className="input-field"
                autoComplete="new-password"
                value={confirmNewPasswordInput}
                onChange={(e) => setConfirmNewPasswordInput(e.target.value)}
                required
              />
            </label>
            <button type="submit" disabled={changingPassword} className="btn-primary w-full">
              {changingPassword ? "Updating password..." : "Update Password & Continue"}
            </button>
            {changePwError && (
              <p className="error m-0" role="alert">
                {changePwError}
              </p>
            )}
          </form>
        </section>
      </main>
    );
  }

  const isAdmin = user.role === "admin";

  return (
    <div className="app-shell h-[100dvh] flex flex-col overflow-hidden bg-slate-50 dark:bg-slate-950">
      <header className="topbar shrink-0 bg-white border-b border-slate-200 dark:bg-slate-900 dark:border-slate-800 px-3 sm:px-4 py-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            {tab === "chat" && (
              <button
                type="button"
                className="btn-secondary md:hidden min-w-[44px] min-h-[44px] px-2.5"
                aria-label="Open conversations menu"
                aria-expanded={drawerOpen}
                onClick={() => setDrawerOpen((open) => !open)}
              >
                <svg
                  width="20"
                  height="20"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  aria-hidden="true"
                >
                  <line x1="3" y1="6" x2="21" y2="6" />
                  <line x1="3" y1="12" x2="21" y2="12" />
                  <line x1="3" y1="18" x2="21" y2="18" />
                </svg>
              </button>
            )}
            <strong className="text-base font-bold tracking-tight text-slate-900 dark:text-slate-100 whitespace-nowrap">
              RodicRAG
            </strong>
          </div>

          <div className="flex items-center gap-2 md:order-3">
            <span className="hidden lg:inline-flex items-center px-2.5 py-1 rounded-full text-xs font-medium bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 max-w-[260px] truncate">
              {user.email} · {user.role}
              {user.packages.length > 0
                ? ` (${user.packages.map((p) => p.code).join(", ")})`
                : ""}
            </span>
            <ThemeToggle theme={theme} onToggle={toggleTheme} />
            <button
              type="button"
              className="btn-secondary whitespace-nowrap"
              onClick={() => {
                setUser(null);
                setToken(null);
                setPdfTarget(null);
                setDrawerOpen(false);
              }}
            >
              Sign out
            </button>
          </div>

          <nav
            aria-label="Main navigation"
            className="order-3 md:order-2 w-full md:w-auto flex items-center gap-1 sm:gap-1.5 overflow-x-auto pt-1 md:pt-0"
          >
            <button
              type="button"
              className={`min-h-[44px] md:min-h-[36px] px-2.5 sm:px-3 py-1.5 rounded-lg text-xs sm:text-sm font-semibold whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                tab === "chat"
                  ? "bg-blue-700 text-white dark:bg-blue-600"
                  : "bg-transparent text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
              onClick={() => switchTab("chat")}
            >
              Chat
            </button>
            <button
              type="button"
              className={`min-h-[44px] md:min-h-[36px] px-2.5 sm:px-3 py-1.5 rounded-lg text-xs sm:text-sm font-semibold whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                tab === "documents"
                  ? "bg-blue-700 text-white dark:bg-blue-600"
                  : "bg-transparent text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
              }`}
              onClick={() => switchTab("documents")}
            >
              Documents
            </button>
            {isAdmin && (
              <>
                <button
                  type="button"
                  className={`min-h-[44px] md:min-h-[36px] px-2.5 sm:px-3 py-1.5 rounded-lg text-xs sm:text-sm font-semibold whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                    tab === "feedback"
                      ? "bg-blue-700 text-white dark:bg-blue-600"
                      : "bg-transparent text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                  onClick={() => switchTab("feedback")}
                >
                  Feedback
                </button>
                <button
                  type="button"
                  className={`min-h-[44px] md:min-h-[36px] px-2.5 sm:px-3 py-1.5 rounded-lg text-xs sm:text-sm font-semibold whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                    tab === "stats"
                      ? "bg-blue-700 text-white dark:bg-blue-600"
                      : "bg-transparent text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                  onClick={() => switchTab("stats")}
                >
                  Stats & Cost
                </button>
                <button
                  type="button"
                  className={`min-h-[44px] md:min-h-[36px] px-2.5 sm:px-3 py-1.5 rounded-lg text-xs sm:text-sm font-semibold whitespace-nowrap shrink-0 transition-colors cursor-pointer ${
                    tab === "users"
                      ? "bg-blue-700 text-white dark:bg-blue-600"
                      : "bg-transparent text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                  }`}
                  onClick={() => switchTab("users")}
                >
                  Users
                </button>
              </>
            )}
          </nav>
        </div>
      </header>

      <div className="workspace flex-1 min-h-0 flex overflow-hidden min-w-0">
        <div
          className={`workspace-main flex-1 min-w-0 min-h-0 flex flex-col ${
            tab === "chat" ? "overflow-hidden p-0 md:p-3 lg:p-4" : "overflow-y-auto p-3 sm:p-4 lg:p-6"
          }`}
        >
          {tab === "chat" && (
            <ChatPanel
              token={token}
              onSelectPdf={setPdfTarget}
              drawerOpen={drawerOpen}
              onCloseDrawer={() => setDrawerOpen(false)}
            />
          )}
          {tab === "documents" && (
            <DocumentsPanel token={token} isAdmin={isAdmin} onSelectPdf={setPdfTarget} />
          )}
          {tab === "feedback" && isAdmin && <FeedbackPanel token={token} />}
          {tab === "stats" && isAdmin && <StatsPanel token={token} />}
          {tab === "users" && isAdmin && <AdminUsersPanel token={token} />}
        </div>

        {pdfTarget && (
          <PdfViewerPane
            token={token}
            target={pdfTarget}
            onClose={() => setPdfTarget(null)}
          />
        )}
      </div>
    </div>
  );
}
