import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../api/client";
import { formatTime, formatUntil, label } from "../lib/format";
import { Lamp, stateLamp } from "../ui/Lamp";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { TableWrap } from "../ui/TableWrap";
import { Empty, ErrorNote, Loading } from "../ui/states";

// The fault switches belong to the simulated vendors, not to the console, so their
// answers are not part of the generated contract. These are the shapes they send.
interface FaultView {
  id: number;
  integration: string;
  kind: string;
  strength: number;
  starts_at: string;
  ends_at: string;
  active: boolean;
  created_by: string;
}

interface FaultList {
  faults: FaultView[];
  kinds: Record<string, string[]>;
  max_minutes: number;
}

interface FaultRequest {
  integration: string;
  kind: string;
  strength: number;
  minutes: number;
}

const WHAT_IT_DOES: Record<string, string> = {
  duplicates: "Delivers the same event two to five times.",
  drops: "Skips deliveries. The statement later shows what is missing.",
  reorder: "Shuffles deliveries inside a window.",
  delay: "Holds deliveries back for minutes.",
  rate_limit_storm: "Answers 429 and asks us to wait.",
  token_expiry: "Rejects the current token. At strength 2 and up it refuses the credentials too.",
  partial_failure: "Fails one page in the middle of a paged pull.",
  schema_change: "Renames a field and changes a type, as a new version would.",
  downtime: "Answers 503.",
  late_statement: "Publishes the next statement hours late.",
  portal_change: "Moves the download control on the statement portal.",
};

const STRENGTHS = [
  { value: 1, name: "1, about a third of events" },
  { value: 2, name: "2, about two thirds" },
  { value: 3, name: "3, everything" },
];

interface DrillStep extends FaultRequest {
  watch: string;
  /** A schedule to run at once, so the effect does not wait for its next turn. */
  schedule?: string;
  /** Ask the vendor to send its newest deliveries again, so there is traffic to act on. */
  resend?: number;
}

/** Five faults that each show a different defense, short enough to watch in one sitting. */
const DRILL: DrillStep[] = [
  {
    integration: "youtube",
    kind: "token_expiry",
    strength: 2,
    minutes: 2,
    schedule: "posts.youtube",
    watch:
      "YouTube refuses our credentials. Its lamp turns to needs reconnect and an alert opens with an owner and a runbook. When the fault has cleared, press Reconnect on the Systems page.",
  },
  {
    integration: "tiktok",
    kind: "rate_limit_storm",
    strength: 1,
    minutes: 2,
    schedule: "posts.tiktok",
    watch:
      "TikTok answers 429. The pull waits as long as it is asked to and loses no attempt. Its runs say deferred, not failed.",
  },
  {
    integration: "instagram",
    kind: "downtime",
    strength: 3,
    minutes: 2,
    schedule: "posts.instagram",
    watch:
      "Instagram answers 503. Pulls back off and try again by themselves. Nothing is written in between.",
  },
  {
    integration: "subscriptions",
    kind: "duplicates",
    strength: 3,
    minutes: 3,
    resend: 5,
    watch:
      "The last five revenue deliveries arrive again, and every new one arrives two to five times. The duplicates are counted on the Systems page and revenue does not change.",
  },
  {
    integration: "links",
    kind: "schema_change",
    strength: 3,
    minutes: 2,
    watch:
      "The link service renames a field. Each batch is set aside whole as a dead letter and an alert opens. The clicks come back when the daily count disagrees and a replay is asked for.",
  },
];

export function ChaosPage() {
  const queryClient = useQueryClient();
  const notice = useNotice();
  const [integration, setIntegration] = useState("youtube");
  const [kind, setKind] = useState("token_expiry");
  const [strength, setStrength] = useState(2);
  const [minutes, setMinutes] = useState(2);
  const [drillRan, setDrillRan] = useState(false);

  const faults = useQuery({
    queryKey: ["chaos", "faults"],
    queryFn: () => api.get<FaultList>("/upstream/admin/faults"),
    refetchInterval: 5_000,
    retry: false,
  });
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["chaos"] });
    void queryClient.invalidateQueries({ queryKey: ["systems"] });
    void queryClient.invalidateQueries({ queryKey: ["alerts"] });
  };
  const start = useMutation({
    mutationFn: (request: FaultRequest) => api.post<FaultView>("/upstream/admin/faults", request),
    onSuccess: (fault) => {
      notice.say(
        `Started ${label(fault.kind).toLowerCase()} on ${label(fault.integration)}. It clears itself ${formatUntil(fault.ends_at, new Date())}.`,
      );
      refresh();
    },
    onError: (error) => notice.say(error.message, true),
  });
  const clear = useMutation({
    mutationFn: (id: number) => api.delete<FaultView>(`/upstream/admin/faults/${id}`),
    onSuccess: (fault) => {
      notice.say(`Cleared ${label(fault.kind).toLowerCase()} on ${label(fault.integration)}.`);
      refresh();
    },
    onError: (error) => notice.say(error.message, true),
  });
  const drill = useMutation({
    mutationFn: async () => {
      for (const step of DRILL) {
        await api.post("/upstream/admin/faults", {
          integration: step.integration,
          kind: step.kind,
          strength: step.strength,
          minutes: step.minutes,
        });
      }
      // Do not wait for the next turn of each loop: pull now, and let the vendors send now.
      for (const step of DRILL) {
        if (step.schedule) await api.post(`/api/systems/schedules/${step.schedule}/run`);
        if (step.resend) {
          await api.post("/upstream/admin/resend", {
            source: step.integration,
            count: step.resend,
          });
        }
      }
      await api.post("/upstream/admin/tick");
    },
    onSuccess: () => {
      setDrillRan(true);
      notice.say("The drill is running: five faults, each clears itself within three minutes.");
      refresh();
    },
    onError: (error) => notice.say(`The drill stopped. ${error.message}`, true),
  });

  if (faults.isPending) return <Loading what="the fault switches" />;
  if (faults.isError) {
    const off = faults.error instanceof ApiError && faults.error.status === 404;
    return (
      <>
        <PageHead title="Chaos" />
        {off ? (
          <Empty>
            The fault switches are off here. They exist only for an admin, and only when the
            deployment runs in demo mode.
          </Empty>
        ) : (
          <ErrorNote error={faults.error} doing="load the fault switches" />
        )}
      </>
    );
  }

  const data = faults.data;
  const now = new Date();
  const kinds = Object.keys(data.kinds).filter((name) => data.kinds[name]?.includes(integration));
  const chosen = kinds.includes(kind) ? kind : (kinds[0] ?? "");
  const integrations = [...new Set(Object.values(data.kinds).flat())].sort();
  const active = data.faults.filter((fault) => fault.active);
  const ended = data.faults.filter((fault) => !fault.active).slice(0, 10);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    start.mutate({ integration, kind: chosen, strength, minutes });
  };

  return (
    <>
      <PageHead title="Chaos">
        Break the simulated vendors on purpose and watch the console say so. Admin only, demo
        only. Every fault clears itself after {data.max_minutes} minutes at most.
      </PageHead>

      <section aria-labelledby="drill">
        <h2 id="drill">The full drill</h2>
        <p className="section__note muted">
          Five faults at once, each on another integration, each showing another defense. It
          takes about three minutes, and two of them leave something for a person to do.
        </p>
        <button
          type="button"
          className="button button--primary"
          disabled={drill.isPending || active.length > 0}
          onClick={() => drill.mutate()}
        >
          Run the full drill
        </button>
        {active.length > 0 && !drill.isPending && (
          <span className="muted inline-note">Wait until the active faults have cleared.</span>
        )}
        <ol className={`drill${drillRan ? " drill--ran" : ""}`}>
          {DRILL.map((step) => (
            <li key={step.integration}>
              <span className="drill__name">
                {label(step.kind)} on {label(step.integration)}, {step.minutes} minutes
              </span>
              {step.watch}
            </li>
          ))}
        </ol>
        <p className="muted">
          Watch it on <Link to="/systems">Systems</Link> and <Link to="/alerts">Alerts</Link>.
          Posts for an integration that stays broken for half an hour turn to cannot confirm on{" "}
          <Link to="/">Today</Link>, never to missed.
        </p>
      </section>

      <section aria-labelledby="active">
        <h2 id="active">Active faults</h2>
        {active.length === 0 ? (
          <Empty>No fault is active. The vendors behave.</Empty>
        ) : (
          <TableWrap label="Active faults">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Integration</th>
                  <th scope="col">Fault</th>
                  <th scope="col" className="num">
                    Strength
                  </th>
                  <th scope="col">Clears itself</th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {active.map((fault) => (
                  <tr key={fault.id}>
                    <th scope="row">{label(fault.integration)}</th>
                    <td>
                      <Lamp kind={{ ...stateLamp("open"), word: label(fault.kind) }} />
                    </td>
                    <td className="num mono">{fault.strength}</td>
                    <td>{formatUntil(fault.ends_at, now)}</td>
                    <td className="actions">
                      <button
                        type="button"
                        className="button"
                        disabled={clear.isPending}
                        onClick={() => clear.mutate(fault.id)}
                      >
                        Clear now
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
      </section>

      <section aria-labelledby="switch">
        <h2 id="switch">One fault</h2>
        <form className="filters" onSubmit={submit}>
          <label className="field field--inline">
            <span>Integration</span>
            <select value={integration} onChange={(event) => setIntegration(event.target.value)}>
              {integrations.map((name) => (
                <option key={name} value={name}>
                  {label(name)}
                </option>
              ))}
            </select>
          </label>
          <label className="field field--inline">
            <span>Fault</span>
            <select value={chosen} onChange={(event) => setKind(event.target.value)}>
              {kinds.map((name) => (
                <option key={name} value={name}>
                  {label(name)}
                </option>
              ))}
            </select>
          </label>
          <label className="field field--inline">
            <span>Strength</span>
            <select value={strength} onChange={(event) => setStrength(Number(event.target.value))}>
              {STRENGTHS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field field--inline">
            <span>Minutes</span>
            <input
              type="number"
              min={1}
              max={data.max_minutes}
              value={minutes}
              onChange={(event) => setMinutes(Number(event.target.value))}
            />
          </label>
          <button type="submit" className="button" disabled={start.isPending || chosen === ""}>
            Start the fault
          </button>
        </form>
        <p className="muted">{WHAT_IT_DOES[chosen] ?? ""}</p>
      </section>

      <section aria-labelledby="ended">
        <h2 id="ended">Ended faults</h2>
        {ended.length === 0 ? (
          <Empty>No fault has run yet.</Empty>
        ) : (
          <TableWrap label="Ended faults">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Integration</th>
                  <th scope="col">Fault</th>
                  <th scope="col" className="num">
                    Strength
                  </th>
                  <th scope="col">Started</th>
                  <th scope="col">Ended</th>
                </tr>
              </thead>
              <tbody>
                {ended.map((fault) => (
                  <tr key={fault.id}>
                    <th scope="row">{label(fault.integration)}</th>
                    <td>{label(fault.kind)}</td>
                    <td className="num mono">{fault.strength}</td>
                    <td>{formatTime(fault.starts_at)}</td>
                    <td>{formatTime(fault.ends_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
      </section>
    </>
  );
}
