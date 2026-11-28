import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { Navigate, useSearchParams } from "react-router";

import { api, ApiError } from "../api/client";
import type { DemoPerson, Me, SignInOptions } from "../api/types";
import { useSession } from "../app/session";
import { label } from "../lib/format";
import { ErrorNote, Loading } from "../ui/states";

/** What each seeded role is there to show. */
const ROLE_NOTE: Record<string, string> = {
  admin: "Sees everything, and has the fault switches.",
  ops_manager: "Sees every creator and every system. Runs jobs and reconnects integrations.",
  account_manager: "Sees their own creators, with revenue.",
  operator: "Sees the accounts they post for. No revenue.",
  finance: "Sees revenue and reconciliation. No integrations.",
};

const ROLE_ORDER = ["ops_manager", "account_manager", "operator", "finance", "admin"];

/** Only a path inside the console. An address from outside is never followed. */
function safeNext(raw: string | null): string {
  return raw !== null && raw.startsWith("/") && !raw.startsWith("//") ? raw : "/";
}

export function SignInPage() {
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const queryClient = useQueryClient();
  const session = useSession();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  useEffect(() => {
    document.title = "Sign in - Callboard";
  }, []);

  const options = useQuery({
    queryKey: ["session", "options"],
    queryFn: () => api.get<SignInOptions>("/api/session/options"),
    staleTime: Infinity,
  });
  const people = useQuery({
    queryKey: ["session", "demo"],
    queryFn: () => api.get<DemoPerson[]>("/api/session/demo"),
    enabled: options.data?.demo_mode === true,
    staleTime: Infinity,
  });

  const signedIn = (me: Me) => {
    queryClient.clear();
    queryClient.setQueryData(["session"], me);
  };
  const demo = useMutation({
    mutationFn: (personId: number) => api.post<Me>("/api/session/demo", { person_id: personId }),
    onSuccess: signedIn,
  });
  const withPassword = useMutation({
    mutationFn: () => api.post<Me>("/api/session", { email, password }),
    onSuccess: signedIn,
  });

  if (session.isSuccess) return <Navigate to={next} replace />;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    withPassword.mutate();
  };
  const refused = withPassword.error instanceof ApiError ? withPassword.error : null;
  const byRole = ROLE_ORDER.map((role) => ({
    role,
    people: (people.data ?? []).filter((person) => person.role === role),
  })).filter((group) => group.people.length > 0);

  return (
    <main className="signin">
      <div className="signin__head">
        <h1>Callboard</h1>
        <p>
          The daily operations board of {options.data?.agency ?? "Kestrel Lane Creators"}: what
          is due, what was missed, and which numbers are verified.
        </p>
        <p className="signin__notice">{options.data?.notice ?? "Demo data. Fictional agency."}</p>
      </div>

      {options.isPending && <Loading what="the sign in options" />}
      {options.isError && <ErrorNote error={options.error} doing="load the sign in page" />}

      {options.data?.demo_mode && (
        <section className="signin__demo" aria-labelledby="demo-title">
          <h2 id="demo-title">Sign in as a demo person</h2>
          <p className="muted">
            Each role sees a different board. The people are made up and need no password.
          </p>
          {people.isPending && <Loading what="the demo people" />}
          {people.isError && <ErrorNote error={people.error} doing="load the demo people" />}
          {demo.isError && <ErrorNote error={demo.error} doing="sign in" />}
          {byRole.map((group) => (
            <div key={group.role} className="signin__role">
              <h3>{label(group.role)}</h3>
              <p className="muted">{ROLE_NOTE[group.role]}</p>
              <ul>
                {group.people.map((person) => (
                  <li key={person.id}>
                    <button
                      type="button"
                      className="button"
                      disabled={demo.isPending}
                      onClick={() => demo.mutate(person.id)}
                    >
                      Sign in as {person.name}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}

      <section className="signin__form" aria-labelledby="password-title">
        <h2 id="password-title">Sign in with a password</h2>
        <form onSubmit={submit} noValidate>
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              name="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </label>
          <label className="field">
            <span>Password</span>
            <input
              type="password"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => setPassword(event.target.value)}
            />
          </label>
          {refused && (
            <p className="field__error" role="alert">
              {refused.message}
            </p>
          )}
          <button
            type="submit"
            className="button button--primary"
            disabled={withPassword.isPending || email === "" || password === ""}
          >
            Sign in
          </button>
        </form>
      </section>
    </main>
  );
}
