"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  Company,
  DashboardSummary,
  refreshAccessToken,
  setAccessToken,
  User,
} from "@/lib/api";

type View = "dashboard" | "clients" | "planned";

const navigation: { label: string; view: View; icon: string }[] = [
  { label: "Dashboard", view: "dashboard", icon: "◫" },
  { label: "Clients", view: "clients", icon: "▦" },
  { label: "Company Vault", view: "planned", icon: "▤" },
  { label: "Tender Discovery", view: "planned", icon: "⌕" },
  { label: "Eligibility Reports", view: "planned", icon: "✓" },
  { label: "Product Catalogue", view: "planned", icon: "◇" },
  { label: "Document Centre", view: "planned", icon: "▧" },
  { label: "Automation Centre", view: "planned", icon: "⟳" },
  { label: "Approval Centre", view: "planned", icon: "◎" },
  { label: "Participation History", view: "planned", icon: "≡" },
  { label: "AI Usage & Cost", view: "planned", icon: "⌁" },
  { label: "Settings", view: "planned", icon: "⚙" },
];

const emptySummary: DashboardSummary = {
  company_count: 0,
  document_count: 0,
  pending_document_verification_count: 0,
  active_tender_count: null,
  matching_tender_count: null,
  tenders_requiring_attention_count: null,
  missing_document_count: null,
  pending_approval_count: null,
  recent_automation_activity_count: null,
  participation_count: null,
};

function messageFrom(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong.";
}

export default function Home() {
  const [user, setUser] = useState<User | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [view, setView] = useState<View>("dashboard");
  const [summary, setSummary] = useState<DashboardSummary>(emptySummary);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [loading, setLoading] = useState(false);
  const [notice, setNotice] = useState("");

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    try {
      const [currentUser, stats, clients] = await Promise.all([
        apiRequest<User>("/auth/me"),
        apiRequest<DashboardSummary>("/dashboard/summary"),
        apiRequest<Company[]>("/companies"),
      ]);
      setUser(currentUser);
      setSummary(stats);
      setCompanies(clients);
      setNotice("");
    } catch (error) {
      setAccessToken(null);
      setUser(null);
      setNotice(messageFrom(error));
    } finally {
      setLoading(false);
      setAuthReady(true);
    }
  }, []);

  useEffect(() => {
    void (async () => {
      if (await refreshAccessToken()) await loadWorkspace();
      else setAuthReady(true);
    })();
  }, [loadWorkspace]);

  async function signIn(token: string) {
    setAccessToken(token);
    await loadWorkspace();
  }

  async function signOut() {
    try {
      await apiRequest("/auth/logout", { method: "POST" });
      setNotice("");
    } catch (error) {
      setNotice(`Local sign-out complete, but server session revocation failed: ${messageFrom(error)}`);
    } finally {
      setAccessToken(null);
      setUser(null);
      setCompanies([]);
      setSummary(emptySummary);
      setView("dashboard");
    }
  }

  if (!authReady) return <LoadingScreen />;
  if (!user) return <AuthScreen onAuthenticated={signIn} initialNotice={notice} />;

  return (
    <main className="min-h-screen bg-canvas">
      <aside className="fixed inset-y-0 left-0 z-10 hidden w-[252px] flex-col border-r border-[#e7ece8] bg-white px-5 py-6 lg:flex">
        <div className="mb-9 flex items-center gap-3 px-2">
          <div className="grid h-10 w-10 place-items-center rounded-xl bg-forest text-lg font-bold text-white">
            B
          </div>
          <div>
            <p className="text-[17px] font-bold tracking-tight">BidPilot</p>
            <p className="text-[11px] font-medium uppercase tracking-[0.16em] text-[#829089]">
              AI workspace
            </p>
          </div>
        </div>
        <p className="mb-3 px-3 text-[10px] font-bold uppercase tracking-[0.18em] text-[#99a49e]">
          Workspace
        </p>
        <nav className="space-y-1">
          {navigation.map((item) => {
            const active = view === item.view && item.view !== "planned";
            return (
              <button
                key={item.label}
                onClick={() => {
                  setView(item.view);
                  setNotice("");
                }}
                className={`flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left text-[13px] font-medium transition ${
                  active
                    ? "bg-mint text-forest"
                    : "text-[#65736c] hover:bg-[#f4f7f5] hover:text-ink"
                }`}
              >
                <span className="w-5 text-center text-base">{item.icon}</span>
                <span>{item.label}</span>
                {item.view === "planned" && (
                  <span className="ml-auto rounded bg-[#f1f3f1] px-1.5 py-0.5 text-[9px] uppercase tracking-wide text-[#8a958e]">
                    Soon
                  </span>
                )}
              </button>
            );
          })}
        </nav>
        <div className="mt-auto rounded-xl bg-[#f5f8f5] p-4">
          <p className="text-xs font-semibold text-ink">Milestone 1</p>
          <p className="mt-1 text-[11px] leading-5 text-[#78857e]">
            Company workspace is ready. Tender and document workflows are in progress.
          </p>
        </div>
      </aside>

      <section className="min-h-screen lg:ml-[252px]">
        <header className="sticky top-0 z-[5] flex h-[72px] items-center justify-between border-b border-[#e7ece8] bg-white/95 px-5 backdrop-blur md:px-9">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-ink">
              {view === "dashboard" ? "Overview" : view === "clients" ? "Clients" : "Workspace"}
            </p>
            <p className="mt-0.5 text-[11px] text-[#87938c]">
              Bid preparation, grounded in verified information
            </p>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-xs text-[#728078] sm:block">{user.email}</span>
            <button
              onClick={() => void signOut()}
              className="rounded-lg border border-[#e5ebe6] px-3 py-2 text-xs font-semibold text-[#53635a] hover:bg-[#f6f8f6]"
            >
              Sign out
            </button>
          </div>
        </header>

        <div className="mx-auto max-w-[1320px] px-5 py-8 md:px-9 md:py-10">
          {notice && <Notice message={notice} />}
          {loading && (
            <p className="mb-4 text-xs text-[#78857e]" role="status">
              Updating workspace…
            </p>
          )}
          {view === "dashboard" && (
            <Dashboard summary={summary} companies={companies} onNavigate={setView} />
          )}
          {view === "clients" && (
            <Clients
              companies={companies}
              onCreated={() => void loadWorkspace()}
            />
          )}
          {view === "planned" && <PlannedView />}
        </div>
      </section>
    </main>
  );
}

function LoadingScreen() {
  return (
    <div className="grid min-h-screen place-items-center bg-canvas text-sm text-[#65736c]">
      Loading BidPilot…
    </div>
  );
}

function Notice({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="mb-5 rounded-xl border border-[#f1d2c7] bg-[#fff7f4] px-4 py-3 text-sm text-[#934e37]"
    >
      {message}
    </div>
  );
}

function AuthScreen({
  onAuthenticated,
  initialNotice,
}: {
  onAuthenticated: (token: string) => Promise<void>;
  initialNotice: string;
}) {
  const [registering, setRegistering] = useState(false);
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(initialNotice);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (registering) {
        await apiRequest<User>("/auth/register", {
          method: "POST",
          body: JSON.stringify({ email, full_name: name, password }),
        });
      }
      const token = await apiRequest<{ access_token: string }>("/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      await onAuthenticated(token.access_token);
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-screen bg-white lg:grid-cols-[1.05fr_0.95fr]">
      <section className="relative hidden overflow-hidden bg-[#153f32] px-12 py-14 text-white lg:flex lg:flex-col lg:justify-between xl:px-20">
        <div className="absolute -right-36 -top-32 h-[440px] w-[440px] rounded-full border border-white/10" />
        <div className="absolute -right-10 -top-6 h-[300px] w-[300px] rounded-full border border-white/10" />
        <div className="relative flex items-center gap-3">
          <div className="grid h-11 w-11 place-items-center rounded-xl bg-white/10 text-lg font-bold">
            B
          </div>
          <span className="text-lg font-bold">BidPilot AI</span>
        </div>
        <div className="relative max-w-[520px] pb-10">
          <p className="mb-5 text-xs font-bold uppercase tracking-[0.22em] text-[#9fd4b2]">
            Tender intelligence
          </p>
          <h1 className="text-4xl font-semibold leading-[1.15] tracking-tight xl:text-[52px]">
            More clarity.
            <br />
            Better bids.
          </h1>
          <p className="mt-6 max-w-[430px] text-sm leading-7 text-white/70">
            A secure workspace to organize client information and prepare for
            public procurement opportunities.
          </p>
          <div className="mt-12 flex items-center gap-2 text-xs text-white/55">
            <span className="h-1.5 w-1.5 rounded-full bg-[#9fd4b2]" />
            Human review stays in control
          </div>
        </div>
        <p className="relative text-[11px] text-white/40">BidPilot AI · Foundation release</p>
      </section>

      <section className="flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-[390px]">
          <div className="mb-10 lg:hidden">
            <p className="text-xl font-bold text-forest">BidPilot AI</p>
            <p className="mt-1 text-xs text-[#78857e]">Tender intelligence workspace</p>
          </div>
          <p className="text-xs font-bold uppercase tracking-[0.16em] text-forest">
            {registering ? "Create your workspace account" : "Welcome back"}
          </p>
          <h2 className="mt-3 text-[30px] font-semibold tracking-tight text-ink">
            {registering ? "Get started" : "Sign in"}
          </h2>
          <p className="mt-2 text-sm text-[#7b8881]">
            {registering
              ? "Create an account to manage your client workspace."
              : "Sign in to continue to your workspace."}
          </p>
          <form onSubmit={submit} className="mt-8 space-y-4">
            {registering && (
              <label className="block text-xs font-semibold text-[#4c5d53]">
                Full name
                <input
                  required
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  autoComplete="name"
                  className="mt-2 w-full rounded-lg border border-[#dfe6e1] px-3.5 py-3 text-sm font-normal outline-none transition focus:border-forest focus:ring-2 focus:ring-forest/10"
                  placeholder="Your name"
                />
              </label>
            )}
            <label className="block text-xs font-semibold text-[#4c5d53]">
              Email address
              <input
                type="email"
                required
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                autoComplete="email"
                className="mt-2 w-full rounded-lg border border-[#dfe6e1] px-3.5 py-3 text-sm font-normal outline-none transition focus:border-forest focus:ring-2 focus:ring-forest/10"
                placeholder="you@company.com"
              />
            </label>
            <label className="block text-xs font-semibold text-[#4c5d53]">
              Password
              <input
                type="password"
                required
                minLength={registering ? 12 : 1}
                maxLength={128}
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                autoComplete={registering ? "new-password" : "current-password"}
                className="mt-2 w-full rounded-lg border border-[#dfe6e1] px-3.5 py-3 text-sm font-normal outline-none transition focus:border-forest focus:ring-2 focus:ring-forest/10"
                placeholder={registering ? "At least 12 characters" : "Your password"}
              />
            </label>
            {error && <Notice message={error} />}
            <button
              disabled={busy}
              className="w-full rounded-lg bg-forest px-4 py-3 text-sm font-semibold text-white transition hover:bg-[#194b3a]"
            >
              {busy ? "Please wait…" : registering ? "Create account" : "Sign in"}
            </button>
          </form>
          <p className="mt-6 text-center text-xs text-[#78857e]">
            {registering ? "Already have an account?" : "New to BidPilot?"}{" "}
            <button
              className="font-semibold text-forest hover:underline"
              onClick={() => {
                setRegistering(!registering);
                setError("");
              }}
            >
              {registering ? "Sign in" : "Create account"}
            </button>
          </p>
          {registering && (
            <p className="mt-5 text-center text-[11px] leading-5 text-[#9aa49e]">
              Registration creates an account only; it does not connect to a
              procurement portal or submit any information externally.
            </p>
          )}
        </div>
      </section>
    </main>
  );
}

function Dashboard({
  summary,
  companies,
  onNavigate,
}: {
  summary: DashboardSummary;
  companies: Company[];
  onNavigate: (view: View) => void;
}) {
  const cards = [
    { label: "Client companies", value: summary.company_count, icon: "▦", tone: "green" },
    { label: "Company documents", value: summary.document_count, icon: "▤", tone: "blue" },
    {
      label: "Pending verification",
      value: summary.pending_document_verification_count,
      icon: "◷",
      tone: "amber",
    },
    { label: "Active tenders", value: summary.active_tender_count, icon: "⌕", tone: "gray" },
    { label: "Pending approvals", value: summary.pending_approval_count, icon: "◎", tone: "gray" },
    { label: "Participation history", value: summary.participation_count, icon: "≡", tone: "gray" },
  ] as const;

  return (
    <>
      <div className="mb-8 flex flex-col justify-between gap-5 md:flex-row md:items-end">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">
            Workspace overview
          </p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">
            Good to see you.
          </h1>
          <p className="mt-2 text-sm text-[#7b8881]">
            Here&apos;s the current state of your client workspace.
          </p>
        </div>
        <button
          onClick={() => onNavigate("clients")}
          className="w-fit rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#194b3a]"
        >
          + Add client company
        </button>
      </div>

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {cards.map((card) => (
          <div key={card.label} className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft">
            <div className="flex items-center justify-between">
              <p className="text-xs font-medium text-[#748178]">{card.label}</p>
              <span
                className={`grid h-8 w-8 place-items-center rounded-lg text-sm ${
                  card.tone === "green"
                    ? "bg-mint text-forest"
                    : card.tone === "blue"
                      ? "bg-[#edf4fb] text-[#4773a2]"
                      : card.tone === "amber"
                        ? "bg-[#fbf2e3] text-[#ae8138]"
                        : "bg-[#f0f3f1] text-[#86918b]"
                }`}
              >
                {card.icon}
              </span>
            </div>
            <p className={`mt-4 text-[28px] font-semibold tracking-tight ${card.value === null ? "text-[#b0b9b3]" : "text-ink"}`}>
              {card.value === null ? "—" : card.value.toLocaleString()}
            </p>
            {card.value === null && (
              <p className="mt-1 text-[10px] text-[#9aa49e]">Available in a later milestone</p>
            )}
          </div>
        ))}
      </div>

      <div className="mt-6 grid gap-5 xl:grid-cols-[1.35fr_0.85fr]">
        <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-sm font-semibold text-ink">Client companies</h2>
              <p className="mt-1 text-xs text-[#87938c]">Your isolated company workspaces</p>
            </div>
            <button
              onClick={() => onNavigate("clients")}
              className="text-xs font-semibold text-forest hover:underline"
            >
              View all
            </button>
          </div>
          {companies.length ? (
            <div className="mt-5 divide-y divide-[#eef1ef]">
              {companies.slice(0, 5).map((company) => (
                <div key={company.id} className="flex items-center gap-3 py-3.5 first:pt-0 last:pb-0">
                  <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-[#edf5ef] text-xs font-bold text-forest">
                    {company.name.slice(0, 1).toUpperCase()}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-semibold text-ink">{company.name}</p>
                    <p className="mt-1 truncate text-[11px] text-[#87938c]">
                      {company.legal_name || "Legal name not added"}
                    </p>
                  </div>
                  <span className="rounded-full bg-[#edf5ef] px-2.5 py-1 text-[10px] font-medium text-forest">
                    Active
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="mt-5 rounded-lg border border-dashed border-[#dfe6e1] px-5 py-8 text-center">
              <p className="text-sm font-medium text-[#53635a]">No client companies yet</p>
              <p className="mt-1 text-xs text-[#87938c]">
                Add a company to start organizing its verified information.
              </p>
              <button
                onClick={() => onNavigate("clients")}
                className="mt-4 text-xs font-semibold text-forest hover:underline"
              >
                Create a company
              </button>
            </div>
          )}
        </section>
        <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
          <h2 className="text-sm font-semibold text-ink">Workspace status</h2>
          <p className="mt-1 text-xs text-[#87938c]">What is currently available</p>
          <div className="mt-5 space-y-4">
            <StatusRow label="Account and authentication" status="Ready" ready />
            <StatusRow label="Client company records" status="Ready" ready />
            <StatusRow label="Persistent data model" status="Ready" ready />
            <StatusRow label="Company document vault" status="In progress" />
            <StatusRow label="Tender intelligence" status="Planned" />
            <StatusRow label="Guided participation" status="Planned" />
          </div>
          <p className="mt-5 border-t border-[#eef1ef] pt-4 text-[11px] leading-5 text-[#87938c]">
            No live portal actions, AI calls, or paid services are performed by this release.
          </p>
        </section>
      </div>
    </>
  );
}

function StatusRow({
  label,
  status,
  ready = false,
}: {
  label: string;
  status: string;
  ready?: boolean;
}) {
  return (
    <div className="flex items-center justify-between gap-3">
      <span className="text-xs text-[#5f6e65]">{label}</span>
      <span className={`shrink-0 text-[10px] font-medium ${ready ? "text-forest" : "text-[#939e97]"}`}>
        {ready && <span className="mr-1">●</span>}
        {status}
      </span>
    </div>
  );
}

function Clients({
  companies,
  onCreated,
}: {
  companies: Company[];
  onCreated: () => void;
}) {
  const [formOpen, setFormOpen] = useState(false);
  const [name, setName] = useState("");
  const [legalName, setLegalName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function createCompany(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiRequest<Company>("/companies", {
        method: "POST",
        body: JSON.stringify({
          name,
          legal_name: legalName || null,
        }),
      });
      setName("");
      setLegalName("");
      setFormOpen(false);
      onCreated();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="mb-7 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">Workspace</p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">Client companies</h1>
          <p className="mt-2 text-sm text-[#7b8881]">
            Company records are isolated to the members you authorize.
          </p>
        </div>
        <button
          onClick={() => setFormOpen(!formOpen)}
          className="w-fit rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#194b3a]"
        >
          {formOpen ? "Cancel" : "+ Add company"}
        </button>
      </div>

      {error && <Notice message={error} />}
      {formOpen && (
        <form
          onSubmit={createCompany}
          className="mb-5 rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6"
        >
          <h2 className="text-sm font-semibold text-ink">New client company</h2>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <label className="text-xs font-semibold text-[#4c5d53]">
              Display name
              <input
                required
                maxLength={200}
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="mt-2 w-full rounded-lg border border-[#dfe6e1] px-3.5 py-3 text-sm font-normal outline-none focus:border-forest"
                placeholder="Example Trading Company"
              />
            </label>
            <label className="text-xs font-semibold text-[#4c5d53]">
              Registered legal name <span className="font-normal text-[#9aa49e]">Optional</span>
              <input
                maxLength={250}
                value={legalName}
                onChange={(event) => setLegalName(event.target.value)}
                className="mt-2 w-full rounded-lg border border-[#dfe6e1] px-3.5 py-3 text-sm font-normal outline-none focus:border-forest"
                placeholder="As registered"
              />
            </label>
          </div>
          <button
            disabled={busy}
            className="mt-5 rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#194b3a]"
          >
            {busy ? "Saving…" : "Create company"}
          </button>
        </form>
      )}

      <div className="overflow-hidden rounded-xl border border-[#e8ede9] bg-white shadow-soft">
        <div className="grid grid-cols-[1fr_auto] border-b border-[#eef1ef] px-5 py-3 text-[10px] font-bold uppercase tracking-[0.14em] text-[#929d96] md:grid-cols-[1fr_1fr_130px]">
          <span>Company</span>
          <span className="hidden md:block">Legal name</span>
          <span className="text-right">Workspace</span>
        </div>
        {companies.length ? (
          companies.map((company) => (
            <div
              key={company.id}
              className="grid grid-cols-[1fr_auto] items-center border-b border-[#f0f2f0] px-5 py-4 last:border-b-0 md:grid-cols-[1fr_1fr_130px]"
            >
              <div className="flex min-w-0 items-center gap-3">
                <div className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-[#edf5ef] text-xs font-bold text-forest">
                  {company.name.slice(0, 1).toUpperCase()}
                </div>
                <span className="truncate text-xs font-semibold text-ink">{company.name}</span>
              </div>
              <span className="hidden truncate pr-3 text-xs text-[#738078] md:block">
                {company.legal_name || "—"}
              </span>
              <span className="text-right text-[11px] font-medium text-forest">Active</span>
            </div>
          ))
        ) : (
          <div className="px-5 py-12 text-center">
            <p className="text-sm font-medium text-[#53635a]">No companies yet</p>
            <p className="mt-1 text-xs text-[#87938c]">
              Create your first client company to establish an isolated workspace.
            </p>
          </div>
        )}
      </div>
    </>
  );
}

function PlannedView() {
  const sections = useMemo(
    () => [
      "Secure document storage and source verification",
      "Supported tender import and analysis",
      "Evidence-backed eligibility and product matching",
      "Human-reviewed document drafts and approvals",
    ],
    [],
  );
  return (
    <section className="mx-auto max-w-2xl rounded-2xl border border-[#e8ede9] bg-white px-7 py-10 shadow-soft md:px-10">
      <div className="grid h-12 w-12 place-items-center rounded-xl bg-mint text-xl text-forest">✳</div>
      <p className="mt-6 text-xs font-semibold uppercase tracking-[0.15em] text-forest">
        Coming in a later milestone
      </p>
      <h1 className="mt-2 text-2xl font-semibold tracking-tight text-ink">
        This workflow is not enabled yet.
      </h1>
      <p className="mt-3 text-sm leading-6 text-[#78857e]">
        This release intentionally avoids placeholder actions. Future work will add:
      </p>
      <ul className="mt-6 space-y-3">
        {sections.map((section) => (
          <li key={section} className="flex items-start gap-3 text-sm text-[#526158]">
            <span className="mt-0.5 text-forest">•</span>
            {section}
          </li>
        ))}
      </ul>
    </section>
  );
}
