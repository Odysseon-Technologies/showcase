import { Fragment, useEffect, useRef, useState } from "react";
import type { ComponentType } from "react";
import { NavLink, Navigate, Route, Routes, matchPath, useLocation } from "react-router-dom";

import { AuthProvider, LoginPage, useAuth } from "./auth";
import { FlowLines } from "./components/FlowLines";
import type { FlowShape } from "./components/FlowLines";
import { ExplainPage, HoverNotes } from "./components/HoverNotes";
import { SecondFactorSetup } from "./components/SecondFactor";
import { Badge, Button, EmptyState } from "./components/ui";
import { noteFor } from "./notes";
import { SignalContext } from "./signal";
import type { Signal } from "./signal";
import { useTheme } from "./hooks/useTheme";
import Landing from "./pages/Landing";
import SetPassword from "./pages/SetPassword";
import Overview from "./pages/Overview";
import Import from "./pages/Import";
import Forecasts from "./pages/Forecasts";
import Inventory from "./pages/Inventory";
import StockHealth from "./pages/StockHealth";
import Planner from "./pages/Planner";
import PlanSummary from "./pages/PlanSummary";
import Scenarios from "./pages/Scenarios";
import Approvals from "./pages/Approvals";
import Evaluation from "./pages/Evaluation";
import Settings from "./pages/Settings";

interface PageDefinition {
  body: ComponentType;
  path: string;
  /** Heading in the menu. Pages with the same heading stand together; Overview and Settings have none. */
  group?: string;
  label: string;
  title: string;
  summary: string;
  /** What the lines above the page draw. */
  shape: FlowShape;
}

const PAGES: readonly PageDefinition[] = [
  {
    path: "/overview",
    shape: "orbit",
    body: Overview,
    label: "Overview",
    title: "Overview",
    summary:
      "What you have, what is at risk and what to do next.",
  },
  {
    path: "/import",
    shape: "converge",
    body: Import,
    group: "Data",
    label: "Import",
    title: "Data Import Centre",
    summary: "Bring in your files. Every row is checked before anything is written.",
  },
  {
    path: "/inventory",
    shape: "wave",
    body: Inventory,
    group: "Data",
    label: "Inventory",
    title: "Inventory & Supply",
    summary: "What is on the shelf, what is on its way and how old the count is.",
  },
  {
    path: "/stock-health",
    shape: "pinch",
    body: StockHealth,
    group: "Data",
    label: "Stock health",
    title: "Stock Health",
    summary: "Money in stock that does not sell, late orders and days without stock.",
  },
  {
    path: "/forecasts",
    shape: "fan",
    body: Forecasts,
    group: "Plan",
    label: "Forecasts",
    title: "Forecast Explorer",
    summary:
      "Expected demand for each SKU and location, with its range.",
  },
  {
    path: "/planner",
    shape: "river",
    body: Planner,
    group: "Plan",
    label: "Planner",
    title: "Replenishment Planner",
    summary:
      "What to order, how much, and why.",
  },
  {
    path: "/approvals",
    shape: "converge",
    body: Approvals,
    group: "Plan",
    label: "Approvals",
    title: "Approval & Export Queue",
    summary: "Check a plan, approve it and export the order list.",
  },
  {
    path: "/evaluation",
    shape: "wave",
    body: Evaluation,
    group: "Check",
    label: "Evaluation",
    title: "Model & Evaluation",
    summary:
      "How accurate the forecasts were, against a simple baseline.",
  },
  {
    path: "/scenarios",
    shape: "pinch",
    body: Scenarios,
    group: "Check",
    label: "Scenarios",
    title: "Scenario Lab",
    summary: "Test an ordering policy on sales that already happened.",
  },
  {
    path: "/settings",
    shape: "orbit",
    body: Settings,
    label: "Settings",
    title: "Settings",
    summary:
      "Policy, calendar, supplier terms and members.",
  },
];

function Page({ page }: { page: PageDefinition }) {
  return (
    <section aria-labelledby="page-title">
      <page.body />
    </section>
  );
}

function Account() {
  const { me, logout } = useAuth();
  const { theme, toggle } = useTheme();
  return (
    <div className="topbar">
      <div className="tenant">{me?.tenant_slug}</div>
      <div className="session">
        <Badge>{me?.role}</Badge>
        <ExplainPage />
        <Button variant="ghost" onClick={toggle}>
          {theme === "dark" ? "Light theme" : "Dark theme"}
        </Button>
        <Button variant="ghost" onClick={() => void logout()}>
          Sign out
        </Button>
      </div>
    </div>
  );
}

const LOADING = "loading";

/**
 * A new page starts at its top, names itself in the tab and takes the focus, so a screen reader reads its heading.
 * `place` is the page, or the screen that stands in its way: sign-in or the two-step setup.
 */
function usePageChange(title: string, place: string) {
  const scroller = useRef<HTMLDivElement>(null);
  const previous = useRef(LOADING);
  useEffect(() => {
    document.title = `${title} · ATLAS`;
    const before = previous.current;
    previous.current = place;
    if (before === place || before === LOADING) return;
    scroller.current?.scrollTo?.(0, 0);
    const heading = ["page-title", "setup-title", "login-title", "main"].map((id) => document.getElementById(id)).find(Boolean);
    heading?.focus({ preventScroll: true });
    const reduced = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? true;
    document.querySelector(".rail [aria-current]")?.scrollIntoView?.({ block: "nearest", inline: "center", behavior: reduced ? "auto" : "smooth" });
  }, [place, title]);
  return scroller;
}

const LINES_NOTE = "The lines behind this heading draw this figure. All lines together are the whole: blue is in order, amber needs work.";

function NotFound() {
  return (
    <EmptyState
      title="Page not found"
      description="That route does not exist in ATLAS."
      action={
        <NavLink className="btn btn-ghost" to="/overview">
          Go to Overview
        </NavLink>
      }
    />
  );
}

function Shell() {
  const { me, checking, reloadMe } = useAuth();
  const [signal, setSignal] = useState<Signal | null>(null);
  const { pathname } = useLocation();
  const page = PAGES.find(({ path }) => matchPath(path, pathname));
  const gate = checking ? LOADING : !me ? "Sign in" : me.second_factor_missing ? "Set up two-step sign-in" : null;
  const scroller = usePageChange(
    gate === LOADING ? "Loading" : (gate ?? page?.title ?? (pathname === "/planner/summary" ? "Plan summary" : "Page not found")),
    gate ?? pathname,
  );
  if (checking) {
    return (
      <p className="loading loading-page" role="status">
        Checking your session…
      </p>
    );
  }
  if (!me) return <LoginPage />;
  if (me.second_factor_missing) {
    return (
      <div className="workspace">
        <header className="band" data-theme="dark">
          <FlowLines shapes={["orbit"]} />
          <Account />
          <h1 id="setup-title" tabIndex={-1}>Set up two-step sign-in</h1>
          <p>Your workspace requires two-step sign-in before you can open ATLAS.</p>
        </header>
        <main className="content" id="main">
          <section className="stack gate-body" aria-labelledby="setup-title">
            <SecondFactorSetup onDone={reloadMe} />
          </section>
        </main>
      </div>
    );
  }
  return (
    <div className="app">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <nav className="rail" aria-label="ATLAS sections" data-theme="dark">
        <p className="wordmark">
          ATLAS <span>Odysseon Technologies</span>
        </p>
        {PAGES.map((item, index) => (
          <Fragment key={item.path}>
            {item.group && item.group !== PAGES[index - 1].group ? <span className="rail-group">{item.group}</span> : null}
            <NavLink to={item.path} data-note={noteFor(item.label)} aria-description={noteFor(item.label)}>
              {item.label}
            </NavLink>
          </Fragment>
        ))}
      </nav>

      <div className="workspace" ref={scroller}>
        <header className={page ? "band" : "band band-slim"} data-theme="dark">
          <FlowLines shapes={[page?.shape ?? "river"]} share={signal?.share} fitted />
          <Account />
          {page ? (
            <>
              <h1 id="page-title" tabIndex={-1}>
                {page.title}
              </h1>
              <p>{page.summary}</p>
              {signal ? (
                <p className="signal">
                  <span data-note={LINES_NOTE}>
                    <strong>{signal.value}</strong> {signal.text}
                  </span>
                </p>
              ) : null}
            </>
          ) : null}
        </header>

        <main className="content" id="main" tabIndex={-1}>
          <SignalContext.Provider value={setSignal}>
            <Routes>
              <Route index element={<Navigate to="/overview" replace />} />
              {PAGES.map((item) => (
                <Route key={item.path} path={item.path} element={<Page key={item.path} page={item} />} />
              ))}
              {/* Not in PAGES so the navigation rail keeps its ten sections. */}
              <Route path="/planner/summary" element={<PlanSummary />} />
              <Route path="*" element={<NotFound />} />
            </Routes>
          </SignalContext.Provider>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <>
      <Routes>
        <Route path="/welcome" element={<Landing />} />
        <Route path="/set-password" element={<SetPassword />} />
        <Route
          path="*"
          element={
            <AuthProvider>
              <Shell />
            </AuthProvider>
          }
        />
      </Routes>
      <HoverNotes />
    </>
  );
}
