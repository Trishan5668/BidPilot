"use client";

import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import {
  apiRequest,
  apiDownload,
  Company,
  CompanyDocument,
  CompanyDocumentVersion,
  DocumentCategory,
  DocumentExtraction,
  documentCategories,
  DashboardSummary,
  FactRevision,
  refreshAccessToken,
  setAccessToken,
  User,
  VaultCompleteness,
  VaultFact,
} from "@/lib/api";

type View = "dashboard" | "clients" | "vault" | "planned";

const navigation: { label: string; view: View; icon: string }[] = [
  { label: "Dashboard", view: "dashboard", icon: "◫" },
  { label: "Clients", view: "clients", icon: "▦" },
  { label: "Company Vault", view: "vault", icon: "▤" },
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

function parseFactValue(value: string): Record<string, unknown> {
  const parsed: unknown = JSON.parse(value);
  if (
    typeof parsed !== "object" ||
    parsed === null ||
    Array.isArray(parsed) ||
    Object.keys(parsed).length === 0
  ) {
    throw new Error("Fact value must be a non-empty JSON object.");
  }
  return parsed as Record<string, unknown>;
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
          <p className="text-xs font-semibold text-ink">Milestone 2</p>
          <p className="mt-1 text-[11px] leading-5 text-[#78857e]">
            Company documents and evidence are managed here for human review.
          </p>
        </div>
      </aside>

      <section className="min-h-screen lg:ml-[252px]">
        <header className="sticky top-0 z-[5] flex h-[72px] items-center justify-between border-b border-[#e7ece8] bg-white/95 px-5 backdrop-blur md:px-9">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-ink">
              {view === "dashboard"
                ? "Overview"
                : view === "clients"
                  ? "Clients"
                  : view === "vault"
                    ? "Company Vault"
                    : "Workspace"}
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
          {view === "vault" && <CompanyVault companies={companies} />}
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
            <StatusRow label="Company document vault" status="Available" ready />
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

function CompanyVault({ companies }: { companies: Company[] }) {
  const [companyId, setCompanyId] = useState(companies[0]?.id ?? "");
  const [documents, setDocuments] = useState<CompanyDocument[]>([]);
  const [facts, setFacts] = useState<VaultFact[]>([]);
  const [completeness, setCompleteness] = useState<VaultCompleteness | null>(null);
  const [selectedDocumentId, setSelectedDocumentId] = useState("");
  const [extraction, setExtraction] = useState<DocumentExtraction | null>(null);
  const [versions, setVersions] = useState<CompanyDocumentVersion[]>([]);
  const [category, setCategory] = useState<DocumentCategory>("gst_certificate");
  const [requiredCategory, setRequiredCategory] = useState<DocumentCategory>("gst_certificate");
  const [expiresOn, setExpiresOn] = useState("");
  const [versionExpiresOn, setVersionExpiresOn] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [versionFile, setVersionFile] = useState<File | null>(null);
  const [supportingText, setSupportingText] = useState("");
  const [factKey, setFactKey] = useState("");
  const [factValue, setFactValue] = useState("");
  const [factPage, setFactPage] = useState("");
  const [factLocator, setFactLocator] = useState("");
  const [editingFactId, setEditingFactId] = useState("");
  const [editFactValue, setEditFactValue] = useState("");
  const [editSupportingText, setEditSupportingText] = useState("");
  const [editFactPage, setEditFactPage] = useState("");
  const [editFactLocator, setEditFactLocator] = useState("");
  const [expandedHistoryId, setExpandedHistoryId] = useState("");
  const [factRevisions, setFactRevisions] = useState<FactRevision[]>([]);
  const [reviewNote, setReviewNote] = useState("");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!companies.some((company) => company.id === companyId)) {
      setCompanyId(companies[0]?.id ?? "");
    }
  }, [companies, companyId]);

  const loadVault = useCallback(async () => {
    if (!companyId) {
      setDocuments([]);
      setFacts([]);
      setCompleteness(null);
      setSelectedDocumentId("");
      return;
    }
    setLoading(true);
    setError("");
    try {
      const [nextDocuments, nextFacts, nextCompleteness] = await Promise.all([
        apiRequest<CompanyDocument[]>(`/companies/${companyId}/documents`),
        apiRequest<VaultFact[]>(`/companies/${companyId}/facts`),
        apiRequest<VaultCompleteness>(`/companies/${companyId}/vault/completeness`),
      ]);
      setDocuments(nextDocuments);
      setFacts(nextFacts);
      setCompleteness(nextCompleteness);
      setSelectedDocumentId((current) =>
        nextDocuments.some((document) => document.id === current)
          ? current
          : (nextDocuments[0]?.id ?? ""),
      );
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setLoading(false);
    }
  }, [companyId]);

  useEffect(() => {
    void loadVault();
  }, [loadVault]);

  const selectedDocument = documents.find(
    (document) => document.id === selectedDocumentId,
  );

  useEffect(() => {
    if (!companyId || !selectedDocumentId) {
      setExtraction(null);
      setVersions([]);
      return;
    }
    let active = true;
    void Promise.all([
      apiRequest<DocumentExtraction>(
        `/companies/${companyId}/documents/${selectedDocumentId}/extraction`,
      ),
      apiRequest<CompanyDocumentVersion[]>(
        `/companies/${companyId}/documents/${selectedDocumentId}/versions`,
      ),
    ])
      .then(([nextExtraction, nextVersions]) => {
        if (active) {
          setExtraction(nextExtraction);
          setVersions(nextVersions);
        }
      })
      .catch((cause: unknown) => {
        if (active) setError(messageFrom(cause));
      });
    return () => {
      active = false;
    };
  }, [companyId, selectedDocumentId]);

  async function uploadDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file || !companyId) return;
    setBusy(true);
    setError("");
    try {
      const body = new FormData();
      body.append("file", file);
      body.append("category", category);
      if (expiresOn) body.append("expires_on", expiresOn);
      const uploaded = await apiRequest<CompanyDocument>(
        `/companies/${companyId}/documents`,
        { method: "POST", body },
      );
      setFile(null);
      setExpiresOn("");
      setSelectedDocumentId(uploaded.id);
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function updateDocumentReview(status: "verified" | "rejected") {
    if (!selectedDocument || (status === "rejected" && !reviewNote.trim())) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/documents/${selectedDocument.id}/review`,
        {
          method: "PATCH",
          body: JSON.stringify({
            status,
            review_note: reviewNote.trim() || null,
          }),
        },
      );
      setReviewNote("");
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function archiveSelectedDocument() {
    if (!selectedDocument) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/documents/${selectedDocument.id}/archive`,
        { method: "POST" },
      );
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function uploadVersion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedDocument || !versionFile) return;
    setBusy(true);
    setError("");
    try {
      const body = new FormData();
      body.append("file", versionFile);
      if (versionExpiresOn) body.append("expires_on", versionExpiresOn);
      await apiRequest<CompanyDocument>(
        `/companies/${companyId}/documents/${selectedDocument.id}/versions`,
        { method: "POST", body },
      );
      setVersionFile(null);
      setVersionExpiresOn("");
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function addRequiredCategory() {
    if (!companyId) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/vault/document-requirements/${requiredCategory}`,
        { method: "PUT" },
      );
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function removeRequiredCategory(item: DocumentCategory) {
    setBusy(true);
    setError("");
    try {
      await apiRequest(
        `/companies/${companyId}/vault/document-requirements/${item}`,
        { method: "DELETE" },
      );
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function createFact(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedDocument) return;
    setBusy(true);
    setError("");
    try {
      await apiRequest<VaultFact>(`/companies/${companyId}/facts`, {
        method: "POST",
        body: JSON.stringify({
          document_id: selectedDocument.id,
          fact_key: factKey,
          fact_value: { value: factValue },
          page_number: factPage ? Number(factPage) : null,
          source_locator: factLocator || null,
          supporting_text: supportingText,
        }),
      });
      setFactKey("");
      setFactValue("");
      setFactPage("");
      setFactLocator("");
      setSupportingText("");
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function verifyFact(fact: VaultFact) {
    setBusy(true);
    setError("");
    try {
      await apiRequest(`/companies/${companyId}/facts/${fact.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          verification_status: "HUMAN_VERIFIED",
          review_note: "Reviewed by a company member",
        }),
      });
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function saveFactEvidence(event: FormEvent<HTMLFormElement>, fact: VaultFact) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await apiRequest<VaultFact>(`/companies/${companyId}/facts/${fact.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          fact_value: parseFactValue(editFactValue),
          supporting_text: editSupportingText,
          page_number: editFactPage ? Number(editFactPage) : null,
          source_locator: editFactLocator || null,
        }),
      });
      setEditingFactId("");
      await loadVault();
    } catch (cause) {
      setError(messageFrom(cause));
    } finally {
      setBusy(false);
    }
  }

  async function toggleFactHistory(fact: VaultFact) {
    if (expandedHistoryId === fact.id) {
      setExpandedHistoryId("");
      return;
    }
    setError("");
    try {
      const history = await apiRequest<FactRevision[]>(
        `/companies/${companyId}/facts/${fact.id}/revisions`,
      );
      setFactRevisions(history);
      setExpandedHistoryId(fact.id);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  }

  async function downloadVersion(version: CompanyDocumentVersion) {
    try {
      const blob = await apiDownload(
        `/companies/${companyId}/documents/${selectedDocumentId}/versions/${version.id}/download`,
      );
      const url = URL.createObjectURL(blob);
      const anchor = window.document.createElement("a");
      anchor.href = url;
      anchor.download = version.filename;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (cause) {
      setError(messageFrom(cause));
    }
  }

  if (!companies.length) {
    return (
      <section className="rounded-xl border border-dashed border-[#dfe6e1] bg-white px-6 py-12 text-center">
        <h1 className="text-xl font-semibold text-ink">Create a company first</h1>
        <p className="mt-2 text-sm text-[#78857e]">
          The vault stores documents inside a company workspace.
        </p>
      </section>
    );
  }

  return (
    <div>
      <div className="mb-7 flex flex-col justify-between gap-4 md:flex-row md:items-end">
        <div>
          <p className="text-xs font-semibold uppercase tracking-[0.15em] text-forest">
            Company Intelligence Vault
          </p>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-ink">
            Documents and evidence
          </h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-[#7b8881]">
            Upload company records, inspect extracted text, and explicitly review each document and fact.
            No AI or OCR verification is represented as human approval.
          </p>
        </div>
        <label className="text-xs font-semibold text-[#4c5d53]">
          Company workspace
          <select
            value={companyId}
            onChange={(event) => setCompanyId(event.target.value)}
            className="mt-2 block min-w-56 rounded-lg border border-[#dfe6e1] bg-white px-3 py-2.5 text-sm font-normal text-ink"
          >
            {companies.map((company) => (
              <option key={company.id} value={company.id}>{company.name}</option>
            ))}
          </select>
        </label>
      </div>

      {error && <Notice message={error} />}
      {loading && <p className="mb-4 text-xs text-[#78857e]" role="status">Loading vault…</p>}

      <div className="mb-5 grid gap-5 xl:grid-cols-[1.25fr_0.75fr]">
        <form
          onSubmit={uploadDocument}
          className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6"
        >
          <h2 className="text-sm font-semibold text-ink">Add a company document</h2>
          <p className="mt-1 text-xs leading-5 text-[#87938c]">
            Accepted: PDF, DOCX, XLSX, JPG, PNG. Maximum size is set by the API.
          </p>
          <div className="mt-4 grid gap-4 md:grid-cols-2">
            <label className="text-xs font-semibold text-[#4c5d53]">
              Category
              <select
                value={category}
                onChange={(event) => setCategory(event.target.value as DocumentCategory)}
                className="mt-2 w-full rounded-lg border border-[#dfe6e1] bg-white px-3 py-2.5 text-sm font-normal"
              >
                {documentCategories.map((item) => (
                  <option key={item} value={item}>{categoryLabel(item)}</option>
                ))}
              </select>
            </label>
            <label className="text-xs font-semibold text-[#4c5d53]">
              Expiry date <span className="font-normal text-[#9aa49e]">Optional</span>
              <input
                type="date"
                value={expiresOn}
                onChange={(event) => setExpiresOn(event.target.value)}
                className="mt-2 w-full rounded-lg border border-[#dfe6e1] px-3 py-2.5 text-sm font-normal"
              />
            </label>
          </div>
          <input
            type="file"
            accept=".pdf,.docx,.xlsx,.jpg,.jpeg,.png"
            required
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            className="mt-4 block w-full rounded-lg border border-dashed border-[#cfd9d2] p-3 text-xs text-[#65736c] file:mr-3 file:rounded-md file:border-0 file:bg-mint file:px-3 file:py-2 file:text-xs file:font-semibold file:text-forest"
          />
          <button
            disabled={busy || !file}
            className="mt-4 rounded-lg bg-forest px-4 py-2.5 text-xs font-semibold text-white hover:bg-[#194b3a]"
          >
            {busy ? "Working…" : "Upload privately"}
          </button>
        </form>

        <section className="rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
          <div className="flex items-start justify-between gap-3">
            <div>
              <h2 className="text-sm font-semibold text-ink">Required documents</h2>
              <p className="mt-1 text-xs text-[#87938c]">
                {completeness?.completeness_percent === null || completeness?.completeness_percent === undefined
                  ? "No requirements configured"
                  : `${completeness.completeness_percent}% complete`}
              </p>
            </div>
            {completeness?.completeness_percent !== null &&
              completeness?.completeness_percent !== undefined && (
                <span className="rounded-lg bg-mint px-3 py-1.5 text-xs font-semibold text-forest">
                  {completeness.completeness_percent}%
                </span>
              )}
          </div>
          <div className="mt-4 flex gap-2">
            <select
              value={requiredCategory}
              onChange={(event) => setRequiredCategory(event.target.value as DocumentCategory)}
              className="min-w-0 flex-1 rounded-lg border border-[#dfe6e1] bg-white px-3 py-2 text-xs"
              aria-label="Required document category"
            >
              {documentCategories.map((item) => (
                <option key={item} value={item}>{categoryLabel(item)}</option>
              ))}
            </select>
            <button
              type="button"
              disabled={busy}
              onClick={() => void addRequiredCategory()}
              className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs font-semibold text-forest hover:bg-[#f5f8f5]"
            >
              Add
            </button>
          </div>
          <div className="mt-4 space-y-2">
            {completeness?.required_categories.map((item) => {
              const status = completeness.satisfied_categories.includes(item)
                ? "Satisfied"
                : completeness.expired_categories.includes(item)
                  ? "Expired"
                  : completeness.unverified_categories.includes(item)
                    ? "Needs review"
                    : "Missing";
              return (
                <div key={item} className="flex items-center justify-between gap-2 text-xs">
                  <span className="capitalize text-[#53635a]">{categoryLabel(item)}</span>
                  <span className="flex items-center gap-2 text-[#87938c]">
                    {status}
                    <button
                      type="button"
                      disabled={busy}
                      aria-label={`Remove ${categoryLabel(item)} requirement`}
                      onClick={() => void removeRequiredCategory(item)}
                      className="text-[#9aa49e] hover:text-[#934e37]"
                    >
                      Remove
                    </button>
                  </span>
                </div>
              );
            })}
            {!completeness?.required_categories.length && (
              <p className="text-xs text-[#9aa49e]">Add a requirement to track completeness.</p>
            )}
          </div>
        </section>
      </div>

      <div className="grid gap-5 xl:grid-cols-[0.8fr_1.2fr]">
        <section className="overflow-hidden rounded-xl border border-[#e8ede9] bg-white shadow-soft">
          <div className="border-b border-[#eef1ef] px-5 py-4">
            <h2 className="text-sm font-semibold text-ink">Company documents</h2>
            <p className="mt-1 text-xs text-[#87938c]">{documents.length} active documents</p>
          </div>
          {documents.length ? (
            <div className="divide-y divide-[#eef1ef]">
              {documents.map((document) => (
                <button
                  key={document.id}
                  onClick={() => {
                    setSelectedDocumentId(document.id);
                    setReviewNote("");
                  }}
                  className={`block w-full px-5 py-4 text-left transition hover:bg-[#f8faf8] ${
                    selectedDocumentId === document.id ? "bg-[#f3f8f4]" : ""
                  }`}
                >
                  <span className="flex items-start justify-between gap-3">
                    <span className="min-w-0">
                      <span className="block truncate text-xs font-semibold text-ink">{document.filename}</span>
                      <span className="mt-1 block text-[11px] capitalize text-[#87938c]">
                        {categoryLabel(document.category)} · {document.versions_count} version{document.versions_count === 1 ? "" : "s"}
                      </span>
                    </span>
                    <span className="shrink-0 rounded-full bg-[#f0f3f1] px-2 py-1 text-[10px] capitalize text-[#65736c]">
                      {document.status.replace(/_/g, " ")}
                    </span>
                  </span>
                  <span className="mt-2 block text-[10px] text-[#9aa49e]">
                    Extraction: {document.extraction_status.replace(/_/g, " ").toLowerCase()}
                    {document.expires_on ? ` · Expires ${document.expires_on}` : ""}
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <p className="px-5 py-10 text-center text-xs text-[#87938c]">
              No documents yet. Upload one to start the company vault.
            </p>
          )}
        </section>

        <section className="min-w-0 rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
          {selectedDocument && extraction ? (
            <>
              <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-start">
                <div className="min-w-0">
                  <h2 className="truncate text-sm font-semibold text-ink">{selectedDocument.filename}</h2>
                  <p className="mt-1 text-xs capitalize text-[#87938c]">
                    {categoryLabel(selectedDocument.category)} · {extraction.status.replace(/_/g, " ").toLowerCase()}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    if (versions[0]) void downloadVersion(versions[0]);
                  }}
                  disabled={!versions[0] || busy}
                  className="w-fit rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs font-semibold text-forest hover:bg-[#f5f8f5]"
                >
                  Download current
                </button>
              </div>

              {extraction.status.includes("OCR_REQUIRED") && (
                <p className="mt-4 rounded-lg bg-[#fbf2e3] px-3 py-2 text-xs leading-5 text-[#805f29]">
                  OCR is not implemented. This image or scanned page needs text recognition before evidence can be cited.
                </p>
              )}
              {extraction.status === "LIMIT_REACHED" && (
                <p className="mt-4 rounded-lg bg-[#fbf2e3] px-3 py-2 text-xs text-[#805f29]">
                  Extraction reached a safety limit; review the original document.
                </p>
              )}
              <div className="mt-4">
                <h3 className="text-xs font-semibold text-[#53635a]">Extracted text</h3>
                <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-words rounded-lg bg-[#f6f8f6] p-3 text-[11px] leading-5 text-[#53635a]">
                  {extraction.extracted_text || "No machine-readable text was found."}
                </pre>
              </div>

              <div className="mt-5 border-t border-[#eef1ef] pt-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-semibold text-[#53635a]">Human document review</h3>
                  <span className="text-[11px] capitalize text-[#87938c]">{selectedDocument.status.replace(/_/g, " ")}</span>
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {selectedDocument.status !== "verified" && selectedDocument.status !== "expired" && (
                    <>
                    <label className="mt-3 block text-[11px] font-medium text-[#748178]">
                      Review note
                      <input
                        value={reviewNote}
                        onChange={(event) => setReviewNote(event.target.value)}
                        maxLength={2000}
                        className="mt-1.5 w-full rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs"
                        placeholder="Required when rejecting"
                      />
                    </label>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void updateDocumentReview("verified")}
                        className="rounded-lg bg-forest px-3 py-2 text-xs font-semibold text-white"
                      >
                        Mark verified
                      </button>
                      <button
                        type="button"
                        disabled={busy || !reviewNote.trim()}
                        onClick={() => void updateDocumentReview("rejected")}
                        className="rounded-lg border border-[#e7c9bd] px-3 py-2 text-xs font-semibold text-[#934e37]"
                      >
                        Reject
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void archiveSelectedDocument()}
                    className="ml-auto rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs text-[#65736c]"
                  >
                    Archive
                  </button>
                </div>
              </div>

              <div className="mt-5 border-t border-[#eef1ef] pt-5">
                <h3 className="text-xs font-semibold text-[#53635a]">Version history</h3>
                <div className="mt-2 space-y-2">
                  {versions.map((version) => (
                    <div key={version.id} className="flex items-center justify-between gap-2 text-[11px]">
                      <span className="truncate text-[#748178]">
                        v{version.version_number} · {version.filename}
                      </span>
                      <button
                        type="button"
                        onClick={() => void downloadVersion(version)}
                        className="shrink-0 font-semibold text-forest hover:underline"
                      >
                        Download
                      </button>
                    </div>
                  ))}
                </div>
                <form onSubmit={uploadVersion} className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-end">
                  <input
                    type="file"
                    accept={`.${selectedDocument.filename.split(".").pop()}`}
                    required
                    onChange={(event) => setVersionFile(event.target.files?.[0] ?? null)}
                    className="min-w-0 flex-1 text-[11px] text-[#65736c]"
                  />
                  <label className="text-[10px] text-[#748178]">
                    New expiry (optional)
                    <input
                      type="date"
                      value={versionExpiresOn}
                      onChange={(event) => setVersionExpiresOn(event.target.value)}
                      className="mt-1 block rounded-lg border border-[#dfe6e1] px-2 py-1.5 text-xs"
                    />
                  </label>
                  <button
                    disabled={busy || !versionFile}
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs font-semibold text-forest"
                  >
                    Add version
                  </button>
                </form>
                <p className="mt-2 text-[10px] text-[#9aa49e]">
                  Leaving expiry blank keeps the current expiry date.
                </p>
              </div>

              <form onSubmit={createFact} className="mt-5 border-t border-[#eef1ef] pt-5">
                <h3 className="text-xs font-semibold text-[#53635a]">Record a source-backed fact</h3>
                <p className="mt-1 text-[11px] leading-5 text-[#87938c]">
                  The supporting quote must match extracted text. Add a locator for a paragraph or spreadsheet row when available.
                </p>
                <div className="mt-3 grid gap-3 sm:grid-cols-2">
                  <input
                    required
                    value={factKey}
                    onChange={(event) => setFactKey(event.target.value)}
                    maxLength={120}
                    placeholder="Fact key"
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs"
                  />
                  <input
                    required
                    value={factValue}
                    onChange={(event) => setFactValue(event.target.value)}
                    placeholder="Fact value"
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs"
                  />
                  <input
                    type="number"
                    min={1}
                    value={factPage}
                    onChange={(event) => setFactPage(event.target.value)}
                    placeholder="Page number (optional)"
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs"
                  />
                  <input
                    value={factLocator}
                    onChange={(event) => setFactLocator(event.target.value)}
                    maxLength={255}
                    placeholder="Source locator (e.g. paragraph:1 or sheet:Summary:row:4)"
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs sm:col-span-2"
                  />
                  <textarea
                    required
                    value={supportingText}
                    onChange={(event) => setSupportingText(event.target.value)}
                    maxLength={5000}
                    placeholder="Exact supporting quote from extracted text"
                    rows={2}
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs sm:col-span-2"
                  />
                </div>
                <button
                  disabled={busy || !extraction.extracted_text}
                  className="mt-3 rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs font-semibold text-forest hover:bg-[#f5f8f5]"
                >
                  Save unverified fact
                </button>
              </form>
            </>
          ) : (
            <p className="py-12 text-center text-xs text-[#87938c]">
              Select a document to inspect its extraction, versions, and review status.
            </p>
          )}
        </section>
      </div>

      <section className="mt-5 rounded-xl border border-[#e8ede9] bg-white p-5 shadow-soft md:p-6">
        <h2 className="text-sm font-semibold text-ink">Company facts</h2>
        <p className="mt-1 text-xs text-[#87938c]">
          Facts stay explicitly unverified until a company member reviews them.
        </p>
        {facts.length ? (
          <div className="mt-4 divide-y divide-[#eef1ef]">
            {facts.map((fact) => (
              <div key={fact.id}>
                <div className="flex flex-col justify-between gap-3 py-3 sm:flex-row sm:items-center">
                  <div className="min-w-0">
                  <p className="text-xs font-semibold text-ink">{fact.fact_key}</p>
                  <p className="mt-1 break-words text-xs text-[#65736c]">
                    {JSON.stringify(fact.fact_value)}
                    {fact.supporting_text ? ` · “${fact.supporting_text}”` : ""}
                  </p>
                  <p className="mt-1 text-[10px] text-[#9aa49e]">
                    {fact.verification_status.replace(/_/g, " ")}
                    {fact.page_number ? ` · Page ${fact.page_number}` : ""}
                    {fact.source_locator ? ` · ${fact.source_locator}` : ""}
                  </p>
                  {fact.review_note && (
                    <p className="mt-1 text-[10px] text-[#805f29]">{fact.review_note}</p>
                  )}
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-2">
                  {fact.document_id && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => {
                        setEditingFactId(fact.id);
                        setEditFactValue(JSON.stringify(fact.fact_value, null, 2));
                        setEditSupportingText(fact.supporting_text ?? "");
                        setEditFactPage(fact.page_number?.toString() ?? "");
                        setEditFactLocator(fact.source_locator ?? "");
                      }}
                      className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs text-[#65736c]"
                    >
                      Edit evidence
                    </button>
                  )}
                  {fact.verification_status !== "HUMAN_VERIFIED" && (
                    <button
                      type="button"
                      disabled={busy || !fact.document_id}
                      onClick={() => void verifyFact(fact)}
                      className="rounded-lg bg-mint px-3 py-2 text-xs font-semibold text-forest"
                    >
                      Mark human-verified
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void toggleFactHistory(fact)}
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs text-[#65736c]"
                  >
                    {expandedHistoryId === fact.id ? "Hide history" : "History"}
                  </button>
                  </div>
                </div>
              {editingFactId === fact.id && (
                <form
                  onSubmit={(event) => void saveFactEvidence(event, fact)}
                  className="mb-3 grid gap-2 rounded-lg bg-[#f6f8f6] p-3 sm:grid-cols-2"
                >
                  <textarea
                    required
                    value={editFactValue}
                    onChange={(event) => setEditFactValue(event.target.value)}
                    rows={2}
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs"
                    aria-label="Fact value"
                  />
                  <input
                    type="number"
                    min={1}
                    value={editFactPage}
                    onChange={(event) => setEditFactPage(event.target.value)}
                    placeholder="Page number"
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs"
                    aria-label="Fact source page"
                  />
                  <input
                    value={editFactLocator}
                    onChange={(event) => setEditFactLocator(event.target.value)}
                    maxLength={255}
                    placeholder="Source locator"
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs sm:col-span-2"
                    aria-label="Fact source locator"
                  />
                  <textarea
                    required
                    value={editSupportingText}
                    onChange={(event) => setEditSupportingText(event.target.value)}
                    maxLength={5000}
                    rows={2}
                    className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs sm:col-span-2"
                    aria-label="Supporting source text"
                  />
                  <div className="flex gap-2 sm:col-span-2">
                    <button
                      disabled={busy}
                      className="rounded-lg bg-forest px-3 py-2 text-xs font-semibold text-white"
                    >
                      Save evidence
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditingFactId("")}
                      className="rounded-lg border border-[#dfe6e1] px-3 py-2 text-xs text-[#65736c]"
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              )}
              {expandedHistoryId === fact.id && (
                <div className="mb-3 space-y-2 rounded-lg bg-[#f6f8f6] p-3">
                  {factRevisions.length ? factRevisions.map((revision) => (
                    <div key={revision.id} className="text-[11px] text-[#65736c]">
                      <p>
                        {revision.previous_status.replace(/_/g, " ")} → {revision.new_status.replace(/_/g, " ")}
                        {" · "}
                        {new Date(revision.created_at).toLocaleString()}
                      </p>
                      {revision.review_note && <p className="mt-1">{revision.review_note}</p>}
                    </div>
                  )) : (
                    <p className="text-[11px] text-[#87938c]">No revisions recorded yet.</p>
                  )}
                </div>
              )}
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-4 text-xs text-[#9aa49e]">No facts recorded for this company yet.</p>
        )}
      </section>
    </div>
  );
}

function categoryLabel(category: DocumentCategory) {
  return category.replace(/_/g, " ");
}

function PlannedView() {
  const sections = useMemo(
    () => [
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
