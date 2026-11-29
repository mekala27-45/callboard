import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense, useState } from "react";
import type { ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";

import { ApiError } from "../api/client";
import { NotFoundPage } from "../pages/NotFound";
import { PortfolioPage } from "../pages/Portfolio";
import { SignInPage } from "../pages/SignIn";
import { TodayPage } from "../pages/Today";
import { NoticeProvider } from "../ui/Notice";
import { Loading } from "../ui/states";
import { can, RequireSession, useSession } from "./session";
import { Shell } from "./Shell";

// The first download holds what everyone opens first: the sign in, the board for today and
// the portfolio. Every other page loads when it is opened. The creator page matters most,
// because it brings the chart library with it.
const CreatorPage = lazy(() => import("../pages/Creator").then((m) => ({ default: m.CreatorPage })));
const AccountsPage = lazy(() => import("../pages/Accounts").then((m) => ({ default: m.AccountsPage })));
const HealthPage = lazy(() => import("../pages/Health").then((m) => ({ default: m.HealthPage })));
const IncidentPage = lazy(() => import("../pages/Incident").then((m) => ({ default: m.IncidentPage })));
const ReportsPage = lazy(() => import("../pages/Reports").then((m) => ({ default: m.ReportsPage })));
const SystemsPage = lazy(() => import("../pages/Systems").then((m) => ({ default: m.SystemsPage })));
const AlertsPage = lazy(() => import("../pages/Alerts").then((m) => ({ default: m.AlertsPage })));
const RunbookPage = lazy(() => import("../pages/Runbook").then((m) => ({ default: m.RunbookPage })));
const ChaosPage = lazy(() => import("../pages/Chaos").then((m) => ({ default: m.ChaosPage })));
const DrillsPage = lazy(() => import("../pages/Drills").then((m) => ({ default: m.DrillsPage })));

export function makeQueryClient(): QueryClient {
  const client: QueryClient = new QueryClient({
    queryCache: new QueryCache({
      onError: (error, query) => {
        // A session that ended shows up as a 401 on whatever was asked next. Asking for
        // the session again sends the person to the sign in page.
        const ended = error instanceof ApiError && error.status === 401;
        if (ended && query.queryKey[0] !== "session") {
          void client.invalidateQueries({ queryKey: ["session"] });
        }
      },
    }),
    defaultOptions: {
      queries: {
        // Only a failure on our side or on the network is worth a second try.
        retry: (count, error) =>
          count < 2 && error instanceof ApiError && (error.status === 0 || error.status >= 500),
        staleTime: 15_000,
        refetchOnWindowFocus: true,
      },
    },
  });
  return client;
}

/** Not every role has a board for today. Finance starts on the portfolio. */
function Home() {
  const session = useSession();
  return can(session.data, "view_today") ? <TodayPage /> : <Navigate to="/portfolio" replace />;
}

/**
 * A page the role cannot open looks like a page that does not exist. This only keeps the
 * console tidy. The service makes the same decision for itself on every request.
 */
function Needs({ action, children }: { action: string; children: ReactNode }) {
  const session = useSession();
  return can(session.data, action) ? children : <NotFoundPage />;
}

function guarded(action: string, page: ReactNode) {
  return (
    <Needs action={action}>
      <Suspense fallback={<Loading what="the page" />}>{page}</Suspense>
    </Needs>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/sign-in" element={<SignInPage />} />
      <Route
        element={
          <RequireSession>
            <Shell />
          </RequireSession>
        }
      >
        <Route index element={<Home />} />
        <Route path="portfolio" element={guarded("view_portfolio", <PortfolioPage />)} />
        <Route
          path="creators/:creatorId"
          element={
            <Suspense fallback={<Loading what="the creator" />}>
              <CreatorPage />
            </Suspense>
          }
        />
        <Route path="accounts" element={guarded("view_accounts", <AccountsPage />)} />
        <Route path="health" element={guarded("view_health", <HealthPage />)} />
        <Route path="health/:incidentId" element={guarded("view_health", <IncidentPage />)} />
        <Route path="reports" element={guarded("view_reports", <ReportsPage />)} />
        <Route path="systems" element={guarded("view_systems", <SystemsPage />)} />
        <Route path="alerts" element={guarded("ack_alert", <AlertsPage />)} />
        <Route path="runbooks/:key" element={guarded("ack_alert", <RunbookPage />)} />
        <Route path="drills" element={guarded("view_systems", <DrillsPage />)} />
        <Route path="chaos" element={guarded("use_chaos", <ChaosPage />)} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}

export function App() {
  const [client] = useState(makeQueryClient);
  return (
    <QueryClientProvider client={client}>
      <NoticeProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </NoticeProvider>
    </QueryClientProvider>
  );
}
