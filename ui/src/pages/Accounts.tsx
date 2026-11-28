import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { AbsenceOut, AccountRow, AccountsPage, Operator, Reassigned } from "../api/types";
import { can, useMeta, useSession } from "../app/session";
import { addDays, formatCount, formatDay, formatRange, label } from "../lib/format";
import { fieldErrors, messageOf } from "../lib/forms";
import { useParam } from "../lib/params";
import { Dialog } from "../ui/Dialog";
import { Field } from "../ui/Field";
import { Lamp, stateLamp } from "../ui/Lamp";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { Empty, ErrorNote, Loading } from "../ui/states";
import { TableWrap } from "../ui/TableWrap";

const COVER: Record<string, string> = {
  all: "Every account",
  uncovered: "Nobody in on that day",
  no_backup: "No backup at all",
};

const NOTHING: { list: string; ids: ReadonlySet<number> } = { list: "", ids: new Set() };

export function AccountsPage() {
  const session = useSession();
  const meta = useMeta();
  const queryClient = useQueryClient();
  const notice = useNotice();
  const manages = can(session.data, "manage_ownership");
  const today = meta.data?.today ?? "";
  const [day, setDay] = useParam("day");
  const [operator, setOperator] = useParam("operator");
  const [platform, setPlatform] = useParam("platform");
  const [cover, setCover] = useParam("cover", "all");
  const [picked, setPicked] = useState<{ list: string; ids: ReadonlySet<number> }>(NOTHING);
  const [reassigning, setReassigning] = useState(false);

  const filters = { day, operator, platform, cover };
  // A selection belongs to the list it was made in. Change a filter and it is gone.
  const list = JSON.stringify(filters);
  const chosen = picked.list === list ? picked.ids : NOTHING.ids;
  const setChosen = (ids: ReadonlySet<number>) => setPicked({ list, ids });
  const accounts = useInfiniteQuery({
    queryKey: ["accounts", filters],
    queryFn: ({ pageParam }) =>
      api.get<AccountsPage>("/api/accounts", { ...filters, cursor: pageParam, limit: 100 }),
    initialPageParam: 0,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    placeholderData: keepPreviousData,
  });
  const absences = useQuery({
    queryKey: ["absences"],
    queryFn: () => api.get<AbsenceOut[]>("/api/absences"),
  });

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["accounts"] });
    void queryClient.invalidateQueries({ queryKey: ["absences"] });
    void queryClient.invalidateQueries({ queryKey: ["today"] });
  };
  const remove = useMutation({
    mutationFn: (absence: AbsenceOut) => api.delete(`/api/absences/${absence.id}`),
    onSuccess: (_done, absence) => {
      notice.say(`${absence.person} is no longer marked out.`);
      refresh();
    },
    onError: (error) => notice.say(error.message, true),
  });

  if (accounts.isPending) return <Loading what="the accounts" />;
  if (accounts.isError) return <ErrorNote error={accounts.error} doing="load the accounts" />;

  const first = accounts.data.pages[0];
  if (first === undefined) return <Loading what="the accounts" />;
  const rows = accounts.data.pages.flatMap((page) => page.rows);
  const shownDay = first.day;
  const allChosen = rows.length > 0 && rows.every((row) => chosen.has(row.account_id));
  const toggle = (id: number) => {
    const next = new Set(chosen);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setChosen(next);
  };

  return (
    <>
      <PageHead title="Accounts and coverage">
        Who posts for each account, who backs them up, and who is in on{" "}
        {formatDay(shownDay)}. An account is covered when its primary or its backup is in.
      </PageHead>

      {first.uncovered > 0 && (
        <p className="callout callout--mismatch">
          <Lamp kind={stateLamp("open")} wordHidden />
          <span>
            {formatCount(first.uncovered)} {first.uncovered === 1 ? "account has" : "accounts have"}{" "}
            nobody to post on {formatDay(shownDay)}.{" "}
            {cover !== "uncovered" && (
              <button type="button" className="linklike" onClick={() => setCover("uncovered")}>
                Show {first.uncovered === 1 ? "it" : "them"}
              </button>
            )}
          </span>
        </p>
      )}

      <section aria-labelledby="out">
        <h2 id="out">Who is out</h2>
        {absences.isPending && <Loading what="the absences" />}
        {absences.isError && <ErrorNote error={absences.error} doing="load the absences" />}
        {absences.data?.length === 0 && <Empty>Nobody is out, today or in the days ahead.</Empty>}
        {absences.data && absences.data.length > 0 && (
          <TableWrap label="Who is out">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Operator</th>
                  <th scope="col">Days</th>
                  <th scope="col">Note</th>
                  <th scope="col" className="num">
                    Accounts left with nobody
                  </th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {absences.data.map((absence) => (
                  <tr key={absence.id}>
                    <th scope="row">{absence.person}</th>
                    <td>{formatRange(absence.first_day, absence.last_day)}</td>
                    <td>{absence.note || <span className="muted">None</span>}</td>
                    <td
                      className={`num mono${absence.uncovered_accounts > 0 ? " cell--mismatch" : ""}`}
                    >
                      {absence.uncovered_accounts}
                    </td>
                    <td className="actions">
                      {manages && (
                        <button
                          type="button"
                          className="button"
                          disabled={remove.isPending}
                          onClick={() => remove.mutate(absence)}
                        >
                          Remove
                          <span className="sr-only"> the absence of {absence.person}</span>
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
        {manages && today !== "" && (
          <MarkOut operators={first.operators} today={today} onDone={refresh} />
        )}
      </section>

      <section aria-labelledby="map">
        <h2 id="map">Ownership</h2>
        <div className="filters">
          <label className="field field--inline">
            <span>Day</span>
            <input
              type="date"
              value={day || shownDay}
              min={today || undefined}
              onChange={(event) => setDay(event.target.value === today ? "" : event.target.value)}
            />
          </label>
          <label className="field field--inline">
            <span>Operator</span>
            <select value={operator} onChange={(event) => setOperator(event.target.value)}>
              <option value="">All operators</option>
              {first.operators.map((person) => (
                <option key={person.id} value={person.id}>
                  {person.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field field--inline">
            <span>Platform</span>
            <select value={platform} onChange={(event) => setPlatform(event.target.value)}>
              <option value="">All platforms</option>
              {(meta.data?.platforms ?? []).map((name) => (
                <option key={name} value={name}>
                  {label(name)}
                </option>
              ))}
            </select>
          </label>
          <label className="field field--inline">
            <span>Cover</span>
            <select value={cover} onChange={(event) => setCover(event.target.value)}>
              {Object.entries(COVER).map(([value, name]) => (
                <option key={value} value={value}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <span className="filters__count muted" role="status">
            {formatCount(first.total)} {first.total === 1 ? "account" : "accounts"},{" "}
            {formatCount(first.without_backup)} without a backup
          </span>
        </div>

        {manages && (
          <div className="bulk">
            <span role="status">
              {chosen.size === 0
                ? "Select accounts to reassign them together."
                : `${formatCount(chosen.size)} selected`}
            </span>
            <button
              type="button"
              className="button button--primary"
              disabled={chosen.size === 0}
              onClick={() => setReassigning(true)}
            >
              Reassign
            </button>
            {chosen.size > 0 && (
              <button type="button" className="button" onClick={() => setChosen(new Set())}>
                Clear the selection
              </button>
            )}
          </div>
        )}

        {rows.length === 0 ? (
          <Empty>
            {cover === "uncovered"
              ? `Every account has someone in on ${formatDay(shownDay)}.`
              : "No account matches these filters. Clear one of them."}
          </Empty>
        ) : (
          <TableWrap label="Ownership" waiting={accounts.isPlaceholderData}>
            <table className="table">
              <thead>
                <tr>
                  {manages && (
                    <th scope="col" className="pick">
                      <input
                        type="checkbox"
                        aria-label="Select every account in the list"
                        checked={allChosen}
                        onChange={() =>
                          setChosen(allChosen ? new Set() : new Set(rows.map((r) => r.account_id)))
                        }
                      />
                    </th>
                  )}
                  <th scope="col">Account</th>
                  <th scope="col">Platform</th>
                  <th scope="col">Creator</th>
                  <th scope="col">Primary</th>
                  <th scope="col">Backup</th>
                  <th scope="col">Cover on {formatDay(shownDay)}</th>
                  <th scope="col" className="wide">
                    Last handoff note
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <OwnershipRow
                    key={row.account_id}
                    row={row}
                    picked={manages ? chosen.has(row.account_id) : null}
                    onPick={() => toggle(row.account_id)}
                  />
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
        {accounts.hasNextPage && (
          <p className="more">
            <button
              type="button"
              className="button"
              disabled={accounts.isFetchingNextPage}
              onClick={() => void accounts.fetchNextPage()}
            >
              Show more accounts
            </button>
            <span className="muted">
              {formatCount(rows.length)} of {formatCount(first.total)} shown
            </span>
          </p>
        )}
      </section>

      {reassigning && (
        <Reassign
          accounts={rows.filter((row) => chosen.has(row.account_id))}
          operators={first.operators}
          onClose={() => setReassigning(false)}
          onDone={(done) => {
            setReassigning(false);
            setChosen(new Set());
            notice.say(
              done.uncovered_today > 0
                ? `${done.message} ${formatCount(done.uncovered_today)} still have nobody in today.`
                : done.message,
            );
            refresh();
          }}
        />
      )}
    </>
  );
}

interface OwnershipRowProps {
  row: AccountRow;
  /** null when the person may not reassign, so no box is drawn. */
  picked: boolean | null;
  onPick: () => void;
}

function OwnershipRow({ row, picked, onPick }: OwnershipRowProps) {
  const troubled = row.health_state !== "ok" || row.access_state !== "ok";
  return (
    <tr className={row.covered ? undefined : "row--mismatch"}>
      {picked !== null && (
        <td className="pick">
          <input
            type="checkbox"
            aria-label={`Select ${row.handle}`}
            checked={picked}
            onChange={onPick}
          />
        </td>
      )}
      <th scope="row">
        <span className="mono">{row.handle}</span>
        {troubled && (
          <span className="cell__sub">
            <Link to={`/health?account=${row.account_id}`}>
              {row.health_state !== "ok" ? label(row.health_state) : label(row.access_state)}
            </Link>
          </span>
        )}
      </th>
      <td>{label(row.platform)}</td>
      <td>
        <Link to={`/creators/${row.creator_id}`}>{row.creator}</Link>
      </td>
      <td>
        {row.primary.name}
        {row.primary.out && <span className="cell__sub">Out</span>}
      </td>
      <td>
        {row.backup === null ? (
          <span className="muted">No backup</span>
        ) : (
          <>
            {row.backup.name}
            {row.backup.out && <span className="cell__sub">Out</span>}
          </>
        )}
      </td>
      <td>
        <Lamp
          kind={row.covered ? stateLamp("ok") : stateLamp("open")}
          word={row.covered ? "Covered" : "Nobody in"}
        />
        {(!row.covered || row.primary.out) && <span className="cell__sub">{row.cover}</span>}
      </td>
      <td className="wide note">{row.handoff_note || <span className="muted">None</span>}</td>
    </tr>
  );
}

interface MarkOutProps {
  operators: Operator[];
  today: string;
  onDone: () => void;
}

function MarkOut({ operators, today, onDone }: MarkOutProps) {
  const notice = useNotice();
  const [person, setPerson] = useState("");
  const [firstDay, setFirstDay] = useState(today);
  const [lastDay, setLastDay] = useState(today);
  const [note, setNote] = useState("");
  const mark = useMutation({
    mutationFn: () =>
      api.post<AbsenceOut>("/api/absences", {
        person_id: Number(person),
        first_day: firstDay,
        last_day: lastDay,
        note,
      }),
    onSuccess: (absence) => {
      notice.say(
        absence.uncovered_accounts === 0
          ? `${absence.person} is marked out. Every account still has someone in.`
          : `${absence.person} is marked out. ${formatCount(absence.uncovered_accounts)} ${
              absence.uncovered_accounts === 1 ? "account has" : "accounts have"
            } nobody in on at least one of those days.`,
      );
      setPerson("");
      setNote("");
      onDone();
    },
  });
  const wrong = fieldErrors(mark.error);
  const said = messageOf(mark.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    mark.mutate();
  };
  return (
    <form className="form form--row" onSubmit={submit} aria-label="Mark an operator out">
      <Field label="Operator" error={wrong.person_id}>
        {(control) => (
          <select
            {...control}
            required
            value={person}
            onChange={(event) => setPerson(event.target.value)}
          >
            <option value="">Choose an operator</option>
            {operators.map((operator) => (
              <option key={operator.id} value={operator.id}>
                {operator.name}
              </option>
            ))}
          </select>
        )}
      </Field>
      <Field label="First day out" error={wrong.first_day}>
        {(control) => (
          <input
            {...control}
            type="date"
            required
            value={firstDay}
            onChange={(event) => {
              setFirstDay(event.target.value);
              if (event.target.value > lastDay) setLastDay(event.target.value);
            }}
          />
        )}
      </Field>
      <Field label="Last day out" error={wrong.last_day}>
        {(control) => (
          <input
            {...control}
            type="date"
            required
            min={firstDay}
            max={addDays(firstDay, 60)}
            value={lastDay}
            onChange={(event) => setLastDay(event.target.value)}
          />
        )}
      </Field>
      <Field label="Note" error={wrong.note}>
        {(control) => (
          <input
            {...control}
            type="text"
            maxLength={500}
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
        )}
      </Field>
      <button type="submit" className="button" disabled={mark.isPending}>
        Mark out
      </button>
      {said && (
        <p className="field__error form__said" role="alert">
          {said}
        </p>
      )}
    </form>
  );
}

interface ReassignProps {
  accounts: AccountRow[];
  operators: Operator[];
  onClose: () => void;
  onDone: (done: Reassigned) => void;
}

function Reassign({ accounts, operators, onClose, onDone }: ReassignProps) {
  const [primary, setPrimary] = useState("keep");
  const [backup, setBackup] = useState("keep");
  const [note, setNote] = useState("");
  const reassign = useMutation({
    mutationFn: () =>
      api.post<Reassigned>("/api/accounts/reassign", {
        account_ids: accounts.map((account) => account.account_id),
        primary_id: primary === "keep" ? null : Number(primary),
        backup_id: backup === "keep" || backup === "none" ? null : Number(backup),
        clear_backup: backup === "none",
        handoff_note: note,
      }),
    onSuccess: onDone,
  });
  const wrong = fieldErrors(reassign.error);
  const said = messageOf(reassign.error);
  const count = accounts.length;
  const person = (operator: Operator) => (
    <option key={operator.id} value={operator.id}>
      {operator.name}
      {operator.out ? ", out today" : ""} ({operator.primary_for} primary, {operator.backup_for}{" "}
      backup)
    </option>
  );
  const submit = (event: FormEvent) => {
    event.preventDefault();
    reassign.mutate();
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={`Reassign ${formatCount(count)} ${count === 1 ? "account" : "accounts"}`}
      description="The change applies to every selected account, or to none of them. It is written to the audit log."
    >
      <form className="form" onSubmit={submit}>
        <p className="muted mono form__list">
          {accounts
            .slice(0, 4)
            .map((account) => account.handle)
            .join(", ")}
          {count > 4 ? ` and ${formatCount(count - 4)} more` : ""}
        </p>
        <Field label="Primary operator" error={wrong.primary_id}>
          {(control) => (
            <select {...control} value={primary} onChange={(e) => setPrimary(e.target.value)}>
              <option value="keep">Keep the primary each account has</option>
              {operators.map(person)}
            </select>
          )}
        </Field>
        <Field label="Backup operator" error={wrong.backup_id}>
          {(control) => (
            <select {...control} value={backup} onChange={(e) => setBackup(e.target.value)}>
              <option value="keep">Keep the backup each account has</option>
              <option value="none">No backup</option>
              {operators.map(person)}
            </select>
          )}
        </Field>
        <Field
          label="Handoff note"
          error={wrong.handoff_note}
          hint="What the next person has to know: posting times, what the creator approves, anything unusual."
        >
          {(control) => (
            <textarea
              {...control}
              required
              rows={3}
              maxLength={1000}
              value={note}
              onChange={(event) => setNote(event.target.value)}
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
          <button type="submit" className="button button--primary" disabled={reassign.isPending}>
            Reassign {formatCount(count)} {count === 1 ? "account" : "accounts"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
