import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, useLocation } from "react-router";
import { vi } from "vitest";

import { AppRoutes } from "../app/App";
import { NoticeProvider } from "../ui/Notice";
import { me, meta } from "./fixtures";

type Answer = unknown | ((url: URL, body: unknown) => unknown);

export interface Call {
  method: string;
  path: string;
  body: unknown;
  headers: Record<string, string>;
}

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "X-Request-Id": "test-request" },
  });
}

export function refuse(status: number, code: string, message: string): Response {
  return json({ code, message, request_id: "test-request" }, status);
}

/**
 * Stand in for the service. Routes are keyed by method and path. Anything not listed
 * answers 404 in the one error shape, the way the service would.
 */
export function serve(routes: Record<string, Answer>): Call[] {
  const calls: Call[] = [];
  const all: Record<string, Answer> = {
    "GET /api/session": me,
    "GET /api/meta": meta,
    ...routes,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), "http://localhost");
      const method = init?.method ?? "GET";
      const body: unknown = init?.body ? JSON.parse(String(init.body)) : undefined;
      const headers = { ...((init?.headers ?? {}) as Record<string, string>) };
      calls.push({ method, path: url.pathname + url.search, body, headers });
      const answer = all[`${method} ${url.pathname}`];
      if (answer === undefined) {
        return Promise.resolve(
          refuse(404, "not_found", "Nothing here, or nothing you can open."),
        );
      }
      const result: unknown =
        typeof answer === "function" ? (answer as (u: URL, b: unknown) => unknown)(url, body) : answer;
      if (result instanceof Response) return Promise.resolve(result);
      return Promise.resolve(result === null ? new Response(null, { status: 204 }) : json(result));
    }),
  );
  return calls;
}

/** Shows the address the router is at, so a test can read the filters out of it. */
function Address() {
  const location = useLocation();
  return <output data-testid="address">{location.pathname + location.search}</output>;
}

function Providers({ children, at }: { children: ReactNode; at: string }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  });
  return (
    <QueryClientProvider client={client}>
      <NoticeProvider>
        <MemoryRouter initialEntries={[at]}>
          {children}
          <Address />
        </MemoryRouter>
      </NoticeProvider>
    </QueryClientProvider>
  );
}

/** The whole console at an address, signed in as the admin unless a route says otherwise. */
export function renderApp(at: string) {
  return render(
    <Providers at={at}>
      <AppRoutes />
    </Providers>,
  );
}

export function renderWith(ui: ReactNode, at = "/") {
  return render(<Providers at={at}>{ui}</Providers>);
}
