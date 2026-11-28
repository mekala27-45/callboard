import { QueryCache, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, Suspense, useState } from "react";
import type { ReactNode } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";

import { ApiError } from "../api/client";
import { AlertsPage } from "../pages/Alerts";
import { ChaosPage } from "../pages/Chaos";
import { NotFoundPage } from "../pages/NotFound";
import { PortfolioPage } from "../pages/Portfolio";
import { RunbookPage } from "../pages/Runbook";
import { SignInPage } from "../pages/SignIn";
import { SystemsPage } from "../pages/Systems";
import { TodayPage } from "../pages/Today";
import { NoticeProvider } from "../ui/Notice";
import { Loading } from "../ui/states";
import { can, RequireSession, useSession } from "./session";
import { Shell } from "./Shell";

// The creator page is the only one that draws charts. Loading it on demand keeps the chart
// library out of the first download.
const CreatorPage = lazy(() =>
  import("../pages/Creator").then((module) => ({ default: module.CreatorPage })),
);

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
  return <Needs action={action}>{page}</Needs>;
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
        <Route path="systems" element={guarded("view_systems", <SystemsPage />)} />
        <Route path="alerts" element={guarded("ack_alert", <AlertsPage />)} />
        <Route path="runbooks/:key" element={guarded("ack_alert", <RunbookPage />)} />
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
