import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { api, ApiError } from "../api/client";
import type { AlertOut, Me, Meta } from "../api/types";
import { ErrorNote, Loading } from "../ui/states";

export function useSession() {
  return useQuery({
    queryKey: ["session"],
    queryFn: () => api.get<Me>("/api/session"),
    retry: false,
    staleTime: 60_000,
  });
}

export function useMeta() {
  return useQuery({
    queryKey: ["meta"],
    queryFn: () => api.get<Meta>("/api/meta"),
    staleTime: 5 * 60_000,
  });
}

/**
 * The server decides what a person may do. This only hides what would be refused anyway, so
 * nobody is offered a button that answers 403.
 */
export function can(me: Me | undefined, action: string): boolean {
  return me?.permissions.includes(action) ?? false;
}

/** The alerts that are open now. The navigation shows their count, the alerts page lists them. */
export function useOpenAlerts(enabled: boolean) {
  return useQuery({
    queryKey: ["alerts", "live"],
    queryFn: () => api.get<AlertOut[]>("/api/alerts", { state: "live" }),
    enabled,
    refetchInterval: 30_000,
    placeholderData: keepPreviousData,
  });
}

export function useSignOut() {
  const queryClient = useQueryClient();
  return async () => {
    await api.delete("/api/session");
    queryClient.clear();
    window.location.assign("/sign-in");
  };
}

/** Pages behind the sign in. Anyone without a session is sent to it, and back afterwards. */
export function RequireSession({ children }: { children: ReactNode }) {
  const session = useSession();
  const location = useLocation();
  if (session.isPending) return <Loading what="your session" />;
  if (session.isError) {
    const error = session.error;
    if (error instanceof ApiError && error.status === 401) {
      const next = location.pathname + location.search;
      const target = next === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(next)}`;
      return <Navigate to={target} replace />;
    }
    return <ErrorNote error={error} doing="check your session" />;
  }
  return children;
}
