import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { api } from "../api/client";
import type { AccountsPage, IncidentDetail, IncidentsPage } from "../api/types";
import { can, useSession } from "../app/session";
import { addDays, formatTime, label } from "../lib/format";
import { fieldErrors, messageOf } from "../lib/forms";
import { useParam } from "../lib/params";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { FollowUp, incidentLamp, KINDS } from "../ui/incidents";
import { Lamp } from "../ui/Lamp";
import { PageHead } from "../ui/PageHead";
import { Empty, ErrorNote, Loading } from "../ui/states";
import { TableWrap } from "../ui/TableWrap";

const NOTHING: Record<string, string> = {
  active: "No account has trouble right now.",
  overdue: "No follow up is overdue.",
  ended: "No incident has ended yet.",
};

export function HealthPage() {
  const session = useSession();
  const reports = can(session.data, "report_health");
  const [show, setShow] = useParam("show", "active");
  const [kind, setKind] = useParam("kind");
  const [account, setAccount] = useParam("account");
  const [reporting, setReporting] = useState(false);
  const current = show === "overdue" || show === "ended" ? show : "active";

  const incidents = useQuery({
    queryKey: ["incidents", current, kind, account],
    queryFn: () =>
      api.get<IncidentsPage>("/api/health-incidents", {
        show: current,
        kind,
        account_id: account,
        limit: 200,
      }),
    placeholderData: keepPreviousData,
    refetchInterval: 60_000,
  });

  if (incidents.isPending) return <Loading what="the incidents" />;
  if (incidents.isError) return <ErrorNote error={incidents.error} doing="load the incidents" />;
  const page = incidents.data;
  const tabs: [string, string, number][] = [
    ["active", "Active", page.counts.active],
    ["overdue", "Follow up overdue", page.counts.overdue],
    ["ended", "Ended", page.counts.ended],
  ];

  return (
    <>
      <PageHead
        title="Account health"
        actions={
          reports && (
            <button
              type="button"
              className="button button--primary"
              onClick={() => setReporting(true)}
            >
              Report an incident
            </button>
          )
        }
      >
        Warnings, restrictions, bans and lost access. Each incident has one owner and, while it
        is active, a date for the next follow up.
      </PageHead>

      <div className="tabs" role="group" aria-label="Which incidents to show">
        {tabs.map(([value, name, count]) => (
          <button
            key={value}
            type="button"
            className={`tab${current === value ? " tab--here" : ""}`}
            aria-pressed={current === value}
            onClick={() => setShow(value)}
          >
            {name}
            <span className="tab__count mono">{count}</span>
          </button>
        ))}
      </div>
      <div className="filters">
        <label className="field field--inline">
          <span>Kind</span>
          <select value={kind} onChange={(event) => setKind(event.target.value)}>
            <option value="">All kinds</option>
            {KINDS.map((name) => (
              <option key={name} value={name}>
                {label(name)}
              </option>
            ))}
          </select>
        </label>
        {account !== "" && (
          <button type="button" className="button" onClick={() => setAccount("")}>
            Show every account
          </button>
        )}
      </div>

      {page.rows.length === 0 ? (
        <Empty>
          {kind !== "" || account !== ""
            ? "No incident matches these filters. Clear one of them."
            : NOTHING[current]}
        </Empty>
      ) : (
        <TableWrap label="Incidents" waiting={incidents.isPlaceholderData}>
          <table className="table">
            <caption className="sr-only">{label(current)} incidents</caption>
            <thead>
              <tr>
                <th scope="col">Incident</th>
                <th scope="col">Account</th>
                <th scope="col">State</th>
                <th scope="col">Owner</th>
                <th scope="col" className="wide">
                  Opened
                </th>
                <th scope="col">Next follow up</th>
              </tr>
            </thead>
            <tbody>
              {page.rows.map((incident) => (
                <tr key={incident.id} className={incident.overdue ? "row--mismatch" : undefined}>
                  <th scope="row">
                    <Link to={`/health/${incident.id}`}>
                      {label(incident.kind)} on <span className="mono">{incident.handle}</span>
                    </Link>
                    <span className="cell__sub note">{incident.summary}</span>
                  </th>
                  <td>
                    {label(incident.platform)}
                    <span className="cell__sub">
                      <Link to={`/creators/${incident.creator_id}`}>{incident.creator}</Link>
                    </span>
                  </td>
                  <td>
                    <Lamp kind={incidentLamp(incident.state)} />
                  </td>
                  <td>{incident.owner}</td>
                  <td className="wide">{formatTime(incident.opened_at)}</td>
                  <td>
                    <FollowUp incident={incident} today={page.today} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      )}

      {reporting && <Report today={page.today} onClose={() => setReporting(false)} />}
    </>
  );
}

function Report({ today, onClose }: { today: string; onClose: () => void }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  // One key for as long as the form is open: a second press cannot open a second incident.
  const [key] = useState(() => crypto.randomUUID());
  const [account, setAccount] = useState("");
  const [kind, setKind] = useState("warning");
  const [summary, setSummary] = useState("");
  const [reference, setReference] = useState("");
  const [due, setDue] = useState(addDays(today, 1));
  const accounts = useQuery({
    queryKey: ["accounts", "choices"],
    queryFn: () => api.get<AccountsPage>("/api/accounts", { limit: 200 }),
    staleTime: 60_000,
  });
  const report = useMutation({
    mutationFn: () =>
      api.post<IncidentDetail>(
        "/api/health-incidents",
        {
          account_id: Number(account),
          kind,
          summary,
          platform_reference: reference || null,
          follow_up_due: due || null,
        },
        { "Idempotency-Key": key },
      ),
    onSuccess: (incident) => {
      void queryClient.invalidateQueries({ queryKey: ["incidents"] });
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
      void queryClient.invalidateQueries({ queryKey: ["today"] });
      void navigate(`/health/${incident.id}`);
    },
  });
  const wrong = fieldErrors(report.error);
  const said = messageOf(report.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    report.mutate();
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="Report an incident"
      description="Say what happened to the account. Its account manager becomes the owner, and the account is marked until the incident ends."
    >
      <form className="form" onSubmit={submit}>
        <Field label="Account" error={wrong.account_id}>
          {(control) => (
            <select
              {...control}
              required
              value={account}
              onChange={(event) => setAccount(event.target.value)}
            >
              <option value="">
                {accounts.isPending ? "Loading the accounts" : "Choose an account"}
              </option>
              {(accounts.data?.rows ?? []).map((row) => (
                <option key={row.account_id} value={row.account_id}>
                  {row.handle} ({label(row.platform)}, {row.creator})
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="Kind" error={wrong.kind}>
          {(control) => (
            <select {...control} value={kind} onChange={(event) => setKind(event.target.value)}>
              {KINDS.map((name) => (
                <option key={name} value={name}>
                  {label(name)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="What happened" error={wrong.summary}>
          {(control) => (
            <textarea
              {...control}
              required
              rows={3}
              maxLength={500}
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
            />
          )}
        </Field>
        <Field
          label="Case number from the platform"
          error={wrong.platform_reference}
          hint="Leave it empty if there is none yet."
        >
          {(control) => (
            <input
              {...control}
              type="text"
              maxLength={120}
              value={reference}
              onChange={(event) => setReference(event.target.value)}
            />
          )}
        </Field>
        <Field label="Next follow up" error={wrong.follow_up_due}>
          {(control) => (
            <input
              {...control}
              type="date"
              required
              min={today}
              max={addDays(today, 30)}
              value={due}
              onChange={(event) => setDue(event.target.value)}
            />
          )}
        </Field>
        {said && (
          <p className="field__error" role="alert">
            {said}
          </p>
        )}
        <div className="form__actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="button button--primary" disabled={report.isPending}>
            Report the incident
          </button>
        </div>
      </form>
    </Dialog>
  );
}
