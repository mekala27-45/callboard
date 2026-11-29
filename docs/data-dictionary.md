# Data dictionary

Every table and column, and every metric with the SQL that computes it.

This file is written by `scripts/data_dictionary.py`. Types, keys and rules come from the
models. The sentences come from `docs/data-dictionary.toml`. Change them there. A test fails
when a column has no sentence or when this file is out of date.

## What holds everywhere

- **Money** is integer cents in US dollars. No amount is ever a float.
- **Times** are stored in UTC, as `timestamp with time zone`.
- **Days** are agency days in America/New_York. A column named `day` holds one. A day is 23,
  24 or 25 hours long.
- **A figure** is never a bare number. It carries its source, its period, its time zone,
  gross or net, when it was pulled and a status.

| Status | Meaning |
| --- | --- |
| verified | The number agrees with its controlling source. |
| unverified | The controlling source is not in yet, or the day is still settling. |
| stale | The number is older than it may be. The source may have changed it since. |
| mismatch | The number and its controlling source differ, and the day has settled. |

A total adds up verified cells only. It says how many cells it leaves out and why. What the
other cells would add is offered beside it as an estimate, and is never added in.

## Metrics

In the SQL, `:first` and `:last` are the first and the last agency day of a period, both
included. The first column of a result is the value. For a figure the second column is the
number of cells the value leaves out, because they are not verified.

`tests/integration/test_dictionary_sql.py` runs each statement and compares it with what the
console shows for the same period.

### Gross revenue

What fans paid in the period, with refunds and chargebacks taken off. Seven event types are added up: new subscription, renewal, tip, paid message and paid post count up, refund and chargeback count down.

| | |
| --- | --- |
| Unit | US dollars. Stored and added as integer cents. |
| Days and time zone | An event belongs to the agency day of its occurred_at, in America/New_York. The period is whole agency days, first and last included. |
| Gross or net | Gross: before the fee of the platform. |
| Controlling source | The daily statement of the subscription platform. A cell is verified when our events and the statement lines for that creator, day and type agree event by event: none missing, none extra, no amount different. |

```sql
SELECT sum(value) FILTER (WHERE status = 'verified') AS gross_cents,
       count(*) FILTER (WHERE status <> 'verified') AS cells_left_out
FROM app.figure_cells(:first, :last)
WHERE kind = 'revenue'
```

### Net revenue

Gross revenue less the fee the platform keeps, which is 20 percent. The fee is taken per event and rounded per event, so the net of a day is a sum of event nets and never a percentage of a total.

| | |
| --- | --- |
| Unit | US dollars. Stored and added as integer cents. |
| Days and time zone | As for gross revenue. |
| Gross or net | Net: after the fee of the platform, before the commission of the agency. |
| Controlling source | As for gross revenue. A cell is verified only when the net of our events also equals the net of the statement lines. |

```sql
SELECT sum(value_net) FILTER (WHERE status = 'verified') AS net_cents,
       count(*) FILTER (WHERE status <> 'verified') AS cells_left_out
FROM app.figure_cells(:first, :last)
WHERE kind = 'revenue'
```

### New subscribers

How many new subscription events fell into the period. A renewal is not a new subscriber.

| | |
| --- | --- |
| Unit | A count of events. |
| Days and time zone | As for gross revenue. |
| Gross or net | Not money. |
| Controlling source | The daily statement, through the cell of the type new_subscription. |

```sql
SELECT sum(count) FILTER (WHERE status = 'verified') AS new_subscribers,
       count(*) FILTER (WHERE status <> 'verified') AS cells_left_out
FROM app.figure_cells(:first, :last)
WHERE kind = 'revenue' AND sub_key = 'new_subscription'
```

### Link clicks

Clicks on the tracking links of the accounts in the period.

| | |
| --- | --- |
| Unit | A count of clicks. |
| Days and time zone | A click belongs to the agency day of its occurred_at, in America/New_York. |
| Gross or net | Not money. |
| Controlling source | The count of the link service per account and day. A cell is verified when we hold exactly as many clicks as the link service counted. |

```sql
SELECT sum(value) FILTER (WHERE status = 'verified') AS clicks,
       count(*) FILTER (WHERE status <> 'verified') AS cells_left_out
FROM app.figure_cells(:first, :last)
WHERE kind = 'clicks'
```

### Views

Views on each day of the period, added up over the accounts and the days.

| | |
| --- | --- |
| Unit | A count. |
| Days and time zone | The platform reports a day after it has ended. The day is the agency day, in America/New_York. |
| Gross or net | Not money. |
| Controlling source | The platform itself. There is no second source, so verified means current: the snapshot was pulled after the platform stopped adjusting the day, 48 hours after it closed, or within the last 26 hours. An older snapshot of a day that may still change is stale. A value that fails the sanity check is unverified. |

```sql
SELECT sum(value) FILTER (WHERE status = 'verified') AS views,
       count(*) FILTER (WHERE status <> 'verified') AS cells_left_out
FROM app.figure_cells(:first, :last)
WHERE kind = 'social' AND sub_key = 'views'
```

### Followers

Followers on the last day of the period, added up over the accounts. Followers are a level and not a flow, so the days of a period are not added.

| | |
| --- | --- |
| Unit | A count. |
| Days and time zone | The level at the end of the last agency day of the period. |
| Gross or net | Not money. |
| Controlling source | As for views. |

```sql
SELECT sum(value) FILTER (WHERE status = 'verified') AS followers,
       count(*) FILTER (WHERE status <> 'verified') AS cells_left_out
FROM app.figure_cells(:first, :last)
WHERE kind = 'social' AND sub_key = 'followers' AND day = :last
```

### Posts planned and published

For an account, a format and a day: how many posts the plan asks for and how many went out. From the two and from how far the posting data reaches, the console says done, due, missed or cannot confirm. Done: enough posts were seen. Due: the day is still open and the data is fresh. Missed: the day has closed and the data covers all of it. Cannot confirm: everything else. Stale data never says missed.

| | |
| --- | --- |
| Unit | Counts of posts. |
| Days and time zone | A post belongs to the agency day of its published_at, in America/New_York. The plan of a day is the newest plan that started on or before it. |
| Gross or net | Not money. |
| Controlling source | The list of posts of the platform. posts_complete_through on the account says how far that list has been read. |

```sql
SELECT a.id AS account_id, p.format, p.per_day AS planned, COALESCE(n.published, 0) AS published
FROM app.accounts a
JOIN LATERAL (
    SELECT DISTINCT ON (pp.format) pp.format, pp.per_day
    FROM app.posting_plans pp
    WHERE pp.account_id = a.id AND pp.effective_from <= :day
    ORDER BY pp.format, pp.effective_from DESC
) p ON p.per_day > 0
LEFT JOIN (
    SELECT account_id, format, count(*) AS published
    FROM app.posts WHERE day = :day GROUP BY account_id, format
) n ON n.account_id = a.id AND n.format = p.format
WHERE a.opened_on <= :day
ORDER BY a.id, p.format
```

### Uptime over seven days

The share of checks by the outside monitor that passed in the last seven days. The pages show the number of checks beside it, because a share of three checks is not a share of six hundred.

| | |
| --- | --- |
| Unit | Percent, with two decimal places. |
| Days and time zone | The last 168 hours. No day boundary. |
| Gross or net | Not money. |
| Controlling source | The outside monitor, which runs outside the system and posts every result. |

```sql
SELECT round(100.0 * count(*) FILTER (WHERE ok) / NULLIF(count(*), 0), 2) AS percent,
       count(*) AS checks
FROM app.monitor_checks
WHERE at > :now - INTERVAL '7 days'
```

### Model spend of the day

What the calls to the model cost since the agency day began, at the published price per token. At 80 percent of the daily budget an alert opens. At the budget no more calls are made and the rules write every note.

| | |
| --- | --- |
| Unit | US cents, with six decimal places. |
| Days and time zone | Since the start of the current agency day, in America/New_York. |
| Gross or net | Not revenue. A cost. |
| Controlling source | The ledger of calls. The bill of the provider is the controlling source and is not read by the system. |

```sql
SELECT COALESCE(sum(cost_cents), 0) AS cents
FROM app.model_calls
WHERE at >= :day_start
```

## Tables of the console

The schema `app`. The service is the only writer.

### app.absences

A person is out from one day to another, both included.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `person_id` | bigint, refers to app.people | Who is out. |
| `first_day` | date | The first day out. |
| `last_day` | date | The last day out. |
| `note` | text | A reason, if one was given. |
| `created_by` | bigint, refers to app.people | Who entered it. |
| `created_at` | timestamp with time zone | When it was entered. |

Held by the database:

- `ck_absences_ends_after_it_starts`: `last_day >= first_day`

### app.accounts

One social account of a creator on one platform. Two hundred in the demo agency.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `ref` | text, unique | The stable name of the account on the vendor side, for example ac_014. |
| `creator_id` | bigint, refers to app.creators | Whose account it is. |
| `platform` | text | instagram, tiktok, x, snapchat or youtube. |
| `handle` | text | The handle. Every handle ends in _demo, and a check holds that. |
| `is_primary` | boolean | True for the main account of the creator on that platform. It carries the full posting plan. |
| `access_state` | text | ok, needs_reconnect or locked_out. Follows the active incidents of the account. |
| `health_state` | text | ok, warning, restricted or banned. Follows the active incidents of the account. |
| `opened_on` | date | The first day the account exists. No figure is expected before it. |
| `posts_cursor` | text, may be empty | Where the next pull of posts continues. It moves in the same transaction as the rows it covers. |
| `posts_complete_through` | timestamp with time zone, may be empty | The vendor time up to which every post of the account has been seen. A day is only called missed when this covers it. |
| `posts_pulled_at` | timestamp with time zone, may be empty | When posts were last pulled. |
| `posts_error` | text, may be empty | Why the last pull of posts failed. Empty when it worked. |
| `metrics_cursor` | text, may be empty | Where the next pull of daily metrics continues. |
| `metrics_pulled_at` | timestamp with time zone, may be empty | When daily metrics were last pulled. |
| `metrics_error` | text, may be empty | Why the last pull of daily metrics failed. Empty when it worked. |

Held by the database:

- `ck_accounts_access_state`: `access_state IN ('ok', 'needs_reconnect', 'locked_out')`
- `ck_accounts_handle_is_demo`: `handle LIKE '%\_demo'`
- `ck_accounts_health_state`: `health_state IN ('ok', 'warning', 'restricted', 'banned')`
- `ck_accounts_platform`: `platform IN ('instagram', 'tiktok', 'x', 'snapchat', 'youtube')`
- One row per `(platform, handle)`.

### app.alert_rules

The alert rules. They are written from the catalog in the code when the service starts. Thirteen rules.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `key` | text, unique | The short name of the rule, for example data_stale. |
| `name` | text | The name shown in the console. |
| `description` | text | What the rule watches. |
| `severity` | text | high, medium or low. |
| `owner_id` | bigint, refers to app.people | Who owns the rule. |
| `backup_owner_id` | bigint, refers to app.people | Who owns it when the owner is out. |
| `runbook` | text | The page to read when it opens. |
| `threshold` | jsonb | The numbers of the rule, for example the minutes the monitor may stay silent. |
| `enabled` | boolean | False stops the rule. |

Held by the database:

- `ck_alert_rules_severity`: `severity IN ('high', 'medium', 'low')`

### app.alerts

An alert that opened. One live alert per rule and subject. A condition that is still true updates the alert it already opened.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `rule_id` | bigint, refers to app.alert_rules | The rule. |
| `subject` | text | What the alert is about, for example the name of an integration. |
| `title` | text | One line a person can read. |
| `detail` | jsonb | The values the rule saw. |
| `state` | text | open, acknowledged or resolved. |
| `opened_at` | timestamp with time zone | When it opened. |
| `acknowledged_at` | timestamp with time zone, may be empty | When a person said they have it. |
| `acknowledged_by` | bigint, refers to app.people, may be empty | Who. |
| `resolved_at` | timestamp with time zone, may be empty | When it ended. |
| `resolved_by` | bigint, refers to app.people, may be empty | Who ended it. Empty when it resolved itself because its condition cleared. |
| `correlation_id` | text, may be empty | Joins the alert to the log lines of the check that opened it. |

Held by the database:

- `ck_alerts_state`: `state IN ('open', 'acknowledged', 'resolved')`
- One row per `(rule_id, subject)` among rows where `state <> 'resolved'`.

### app.approvals

The answer of a person to a proposed action. One per note.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `note_id` | bigint, unique, refers to app.triage_notes | The note. |
| `decision` | text | approved or declined. |
| `decided_by` | bigint, refers to app.people | Who. |
| `decided_at` | timestamp with time zone | When. |
| `note_hash` | text | The hash of the note as it was read. |
| `evidence_shown` | jsonb | The evidence the person was shown. |

Held by the database:

- `ck_approvals_decision`: `decision IN ('approved', 'declined')`

### app.audit_log

Who changed what, and when. Append only: a trigger refuses every update and delete.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `at` | timestamp with time zone | When. |
| `actor_id` | bigint, refers to app.people, may be empty | The person who did it. Empty when the system or a machine did. |
| `actor_kind` | text | person, system or machine. |
| `action` | text | What was done, as a short key. |
| `entity` | text | The kind of thing it was done to. |
| `entity_id` | text | Which one. |
| `before` | jsonb, may be empty | The values before the change, where there is a before. |
| `after` | jsonb, may be empty | The values after the change. |
| `correlation_id` | text, may be empty | Joins the entry to the log lines and the job of the same request. |

### app.creators

The creators the agency works for. Twenty two in the demo agency. Two of them are sandbox creators.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `ref` | text, unique | The stable name of the creator on the vendor side, for example cr_001. Events and statement lines carry it. |
| `display_name` | text | The name shown in the console. Fictional. |
| `niche` | text | What the creator is known for. |
| `timezone` | text | The time zone of the creator. Reporting days follow the agency time zone, not this one. |
| `status` | text | active or paused. |
| `is_sandbox` | boolean | True for a sandbox creator, whose history has known answers. They sort last on every list. |
| `manager_id` | bigint, refers to app.people | The account manager. |
| `commission_bps` | integer | The share of net revenue the agency keeps, in hundredths of a percent. |
| `start_date` | date | The first day with the agency. No figure is expected before it. |

Held by the database:

- `ck_creators_commission_range`: `commission_bps BETWEEN 0 AND 10000`
- `ck_creators_status`: `status IN ('active', 'paused')`

### app.dead_letters

What could not be processed and was set aside for a person: a delivery with an unknown shape, an event that failed, a job that ran out of attempts.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `kind` | text | schema, processing or job. |
| `source` | text | Where it came from: a vendor or a kind of job. |
| `reference` | text | The delivery, the event or the job it came from. |
| `payload` | jsonb, may be empty | What could not be processed. |
| `reason` | text | Why, in our own words. |
| `created_at` | timestamp with time zone | When it was set aside. |
| `replayed_at` | timestamp with time zone, may be empty | When a person last sent it through again. |
| `replayed_by` | bigint, refers to app.people, may be empty | Who did. |
| `resolved_at` | timestamp with time zone, may be empty | When it went through or was closed. Empty while it is open. |
| `correlation_id` | text, may be empty | Joins it to the log lines of what failed. |

Held by the database:

- `ck_dead_letters_kind`: `kind IN ('schema', 'processing', 'job')`

### app.drill_completions

A drill that someone did, or that a workflow ran.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `drill` | text | The key of the drill, for example restore. |
| `person_id` | bigint, refers to app.people, may be empty | Who did it. Empty when a workflow did. |
| `completed_at` | timestamp with time zone | When. |
| `minutes` | integer | How long it took, 1 to 1440. |
| `passed` | boolean | Whether it ended the way it should. |
| `note` | text | What was seen, in at least ten characters. |

Held by the database:

- `ck_drill_completions_minutes`: `minutes BETWEEN 1 AND 1440`
- `ck_drill_completions_note_says_something`: `char_length(btrim(note)) >= 10`

### app.figure_status

One number and what it can say about itself. A cell is revenue for a creator, day and type, clicks for an account and day, or one social metric for an account and day. Only the trust layer writes here.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `kind` | text | revenue, clicks or social. |
| `creator_id` | bigint, refers to app.creators | The creator. |
| `account_id` | bigint, refers to app.accounts, may be empty | The account. Empty for revenue, which belongs to the creator. |
| `day` | date | The agency day. |
| `sub_key` | text | The revenue type, the word clicks, or followers, views or likes. |
| `status` | text | verified, unverified, stale or mismatch. |
| `reason` | text | One sentence a person can read. |
| `value` | bigint, may be empty | Gross cents for revenue, a count otherwise. Summed from our own rows. |
| `value_net` | bigint, may be empty | Net cents. Revenue only. |
| `count` | integer, may be empty | How many events make up the value. Revenue and clicks only. |
| `control_value` | bigint, may be empty | What the controlling source says: the gross cents of the statement lines, or the count of the link service. |
| `control_count` | integer, may be empty | How many lines the statement has for the cell. For clicks the same number as control_value. |
| `source` | text | Where the status comes from, for example subscription statement. |
| `pulled_at` | timestamp with time zone, may be empty | When the source behind the status was pulled or received. |
| `run_id` | bigint, may be empty | The job run that pulled or received it. |
| `checked_at` | timestamp with time zone | When the status was last decided. |
| `first_verified_at` | timestamp with time zone, may be empty | When the cell was verified for the first time. |
| `restated_at` | timestamp with time zone, may be empty | When the value changed after its day had closed and settled. Empty otherwise. |

Held by the database:

- `ck_figure_status_kind`: `kind IN ('revenue', 'clicks', 'social')`
- `ck_figure_status_status`: `status IN ('verified', 'unverified', 'stale', 'mismatch')`
- One row per `(kind, creator_id, COALESCE(account_id, 0), day, sub_key)`.

### app.health_incident_events

The timeline of an incident. Append only: a trigger refuses every update and delete.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `incident_id` | bigint, refers to app.health_incidents | The incident. |
| `at` | timestamp with time zone | When. |
| `actor_id` | bigint, refers to app.people | Who. |
| `kind` | text | opened, note or moved. |
| `from_state` | text, may be empty | The state before a move. |
| `to_state` | text, may be empty | The state after a move. |
| `body` | text | What the person wrote. |

Held by the database:

- `ck_health_incident_events_kind`: `kind IN ('opened', 'note', 'moved')`

### app.health_incidents

Trouble with one account: a warning, a restriction, a ban, no way in, or a security event.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `account_id` | bigint, refers to app.accounts | The account. |
| `kind` | text | warning, restriction, ban, access_failure or security. |
| `state` | text | open, appeal_sent, waiting_on_platform, waiting_on_creator, recovered, replaced or closed. The first four are active. |
| `summary` | text | What happened, in at least ten characters. |
| `platform_reference` | text, may be empty | The case number of the platform, when there is one. |
| `owner_id` | bigint, refers to app.people | The one person who owns the incident. |
| `opened_by` | bigint, refers to app.people | Who reported it. |
| `opened_at` | timestamp with time zone | When it was reported. |
| `follow_up_due` | date, may be empty | The day of the next look. An active incident always has one. |
| `ended_at` | timestamp with time zone, may be empty | When it ended. Set exactly when the state is one of the last three. |
| `updated_at` | timestamp with time zone | When it last changed. |
| `idempotency_key` | text, unique, may be empty | Sent by the form. The same request sent twice opens one incident. |

Held by the database:

- `ck_health_incidents_active_has_a_follow_up`: `state NOT IN ('appeal_sent', 'open', 'waiting_on_creator', 'waiting_on_platform') OR follow_up_due IS NOT NULL`
- `ck_health_incidents_ended_has_its_time`: `(state IN ('closed', 'recovered', 'replaced')) = (ended_at IS NOT NULL)`
- `ck_health_incidents_kind`: `kind IN ('warning', 'restriction', 'ban', 'access_failure', 'security')`
- `ck_health_incidents_state`: `state IN ('open', 'appeal_sent', 'waiting_on_platform', 'waiting_on_creator', 'recovered', 'replaced', 'closed')`
- `ck_health_incidents_summary_says_something`: `char_length(btrim(summary)) >= 10`

### app.inbox

Every webhook delivery, written before anything else is done with it.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `source` | text | subscriptions or links. |
| `delivery_id` | text | The id the vendor gave the delivery. Unique per source among deliveries with a good signature. That is what makes a second arrival a duplicate. |
| `payload` | jsonb, may be empty | The body as it was sent. Empty for a delivery with a bad signature or an old time stamp, whose body is not kept. |
| `body_sha256` | text | A hash of the body. |
| `size` | integer | The size of the body in bytes. |
| `signature_ok` | boolean | Whether the signature and its time stamp were right. A delivery that fails here is counted and never processed. |
| `received_at` | timestamp with time zone | When it arrived. |
| `processed_at` | timestamp with time zone, may be empty | When its events were stored. Empty while it waits, and after it failed. |
| `attempts` | integer | How many times processing was tried. |
| `duplicates` | integer | How many times the same delivery arrived again. |
| `error` | text, may be empty | Why processing failed. Empty when it worked. |
| `correlation_id` | text, may be empty | Joins the delivery to its log lines and its job. |

Held by the database:

- `ck_inbox_source`: `source IN ('subscriptions', 'links')`
- One row per `(source, delivery_id)` among rows where `signature_ok`.

### app.integrations

One row per vendor connection: five platforms, the subscription platform and the link service.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `kind` | text, unique | instagram, tiktok, x, snapchat, youtube, subscriptions or links. |
| `state` | text | ok, degraded, needs_reconnect or paused. |
| `credential_cipher` | text | The long lived credential, encrypted. Nothing returns it to a screen. |
| `credential_expires_at` | timestamp with time zone, may be empty | When the credential runs out. An alert opens seven days before. |
| `token_cipher` | text, may be empty | The short lived access token, encrypted. |
| `token_expires_at` | timestamp with time zone, may be empty | When the access token runs out. The connector asks for a new one at the next request that needs it. The statement and the link summary are asked for once per day, so for those two vendors this time can lie in the past. |
| `connected_at` | timestamp with time zone | When it was last connected. A value that changes for a day before this is a first load, not a restatement. |
| `last_success_at` | timestamp with time zone, may be empty | When a pull job for this vendor last ended well. A job that had nothing to ask the vendor for counts too. |
| `last_attempt_at` | timestamp with time zone, may be empty | When a pull job last reported on this vendor, whether it went well or not. |
| `last_error` | text, may be empty | Why the last call failed, in our own words. Empty when it worked. |
| `consecutive_failures` | integer | Failed calls in a row. Zero after a success. |
| `throttled_until` | timestamp with time zone, may be empty | The vendor asked us to wait until then. |
| `owner_id` | bigint, refers to app.people | Who owns the connection. |
| `backup_owner_id` | bigint, refers to app.people | Who owns it when the owner is out. |

Held by the database:

- `ck_integrations_kind`: `kind IN ('instagram', 'tiktok', 'x', 'snapchat', 'youtube', 'subscriptions', 'links')`
- `ck_integrations_state`: `state IN ('ok', 'degraded', 'needs_reconnect', 'paused')`

### app.job_runs

One row per attempt to run a job: when, how long, how many rows, how it ended.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `job_id` | bigint, refers to app.jobs, may be empty | The job. Empty once the job row has been pruned. |
| `job_type` | text | The kind of work. |
| `integration` | text, may be empty | The vendor it talked to, when it talked to one. |
| `attempt` | integer | Which attempt this was, from 1. |
| `started_at` | timestamp with time zone | When it started. |
| `ended_at` | timestamp with time zone | When it ended. |
| `rows_read` | integer | Rows read from the vendor. |
| `rows_written` | integer | Rows written to our tables. |
| `status` | text | ok, failed or deferred. Deferred means the vendor could not be asked now and the job waits. |
| `error` | text, may be empty | What went wrong, cut to 500 characters. For a failed run it is the name of the kind of the error, a colon and its message. For a deferred run it is why the job waits. The console takes the name GiveUp off before it shows the text. The evidence for the model reads the kind from the first word. |
| `correlation_id` | text | Joins the run to its log lines. |

Held by the database:

- `ck_job_runs_status`: `status IN ('ok', 'failed', 'deferred')`

### app.jobs

The queue. A worker takes a job by leasing its row.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `type` | text | What kind of work, for example pull_posts. |
| `payload` | jsonb | The arguments of the work. |
| `status` | text | queued, running, done or dead. |
| `run_after` | timestamp with time zone | Not before this time. A retry moves it forward. |
| `attempts` | integer | How many times it was started. |
| `max_attempts` | integer | After this many failed attempts the job is dead and a dead letter is written. |
| `lease_until` | timestamp with time zone, may be empty | The worker holds the job until then. A lease that runs out gives the job back to the queue. |
| `leased_by` | text, may be empty | Which worker holds it. |
| `last_error` | text, may be empty | Why the last attempt failed. |
| `dedupe_key` | text, may be empty | At most one waiting job per key. The key frees when the job starts, so a request that arrives during a run queues one more run. |
| `integration` | text, may be empty | The vendor the job talks to, when it talks to one. |
| `correlation_id` | text | Joins the job to its log lines and to what queued it. |
| `created_at` | timestamp with time zone | When it was queued. |
| `finished_at` | timestamp with time zone, may be empty | When it ended, done or dead. |

Held by the database:

- `ck_jobs_status`: `status IN ('queued', 'running', 'done', 'dead')`
- One row per `(dedupe_key)` among rows where `status = 'queued'`.

### app.legacy_sales

The rows of the SQLite file that the legacy morning report kept, moved here as they were.

| Column | Type | Meaning |
| --- | --- | --- |
| `legacy_rowid` | bigint, key | The row number in the old file. Also the key. |
| `event_id` | text | The id of the event. |
| `creator_ref` | text | The creator, by the name the vendor uses. |
| `kind` | text | The revenue type as the old script stored it. |
| `gross_cents` | bigint | What the fan paid, in cents. |
| `fee_cents` | bigint | The fee of the platform, in cents. |
| `net_cents` | bigint | Gross less fee, in cents. |
| `legacy_day` | date | The day the old script filed it under: the local day of the machine it ran on. |
| `loaded_at` | text | When the old script loaded it, as the text it stored. |

### app.link_clicks

Clicks on tracking links, as they arrived by webhook.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `event_id` | text, unique | The id the link service gave the click. Unique. |
| `account_id` | bigint, refers to app.accounts | The account whose link was clicked. |
| `occurred_at` | timestamp with time zone | When it happened. |
| `day` | date | The agency day of occurred_at. |
| `received_at` | timestamp with time zone | When we stored it. |
| `inbox_id` | bigint, may be empty | The delivery it arrived in, when it arrived in one. |

### app.link_summaries

The count of the link service per account and day. The controlling source for clicks.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `account_id` | bigint, refers to app.accounts | The account. |
| `day` | date | The agency day. |
| `clicks` | integer | How many clicks the link service counted. |
| `pulled_at` | timestamp with time zone | When the link service was asked. |
| `run_id` | bigint, may be empty | The job run that pulled it. |

Held by the database:

- `ck_link_summaries_clicks`: `clicks >= 0`
- One row per `(account_id, day)`.

### app.model_calls

The ledger of calls to the model: what was asked for, how it ended, what it cost.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `at` | timestamp with time zone | When. |
| `purpose` | text | What the call was for. Today only triage. |
| `subject` | text | What it was about, for example alert:12. |
| `model` | text | The model that was asked. |
| `step` | integer | Which request of the conversation this was. |
| `outcome` | text | ok, failed or refused. Refused means the request was not sent. |
| `error` | text, may be empty | Our own word for what went wrong: timeout, unreachable, rate_limited, provider_error, key_refused, request_refused, unreadable_answer, cut_off or redaction_refused. The text of the provider is never stored. |
| `attempts` | integer | How many times the request was sent. |
| `input_tokens` | integer | Tokens sent. |
| `output_tokens` | integer | Tokens received. |
| `cost_cents` | numeric(12, 6) | The cost at the published price, in cents with six decimal places. |
| `duration_ms` | integer | How long it took, in milliseconds. |
| `correlation_id` | text, may be empty | Joins the call to its log lines. |

### app.monitor_checks

Every result the outside monitor posted.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `at` | timestamp with time zone | When the result arrived. |
| `ok` | boolean | Whether every check passed. |
| `source` | text | Who ran the checks. |
| `commit` | text, may be empty | The commit the live service reported. |
| `checks` | jsonb | The single checks with their results. |

### app.ownership

Who posts for an account, and who backs them up. One row per account.

| Column | Type | Meaning |
| --- | --- | --- |
| `account_id` | bigint, key, refers to app.accounts | The account. Also the key. |
| `primary_id` | bigint, refers to app.people | The operator who posts. |
| `backup_id` | bigint, refers to app.people, may be empty | Who posts when the primary is out. Empty when there is nobody. Never the same person as the primary. |
| `handoff_note` | text | What the next person needs to know. |
| `updated_at` | timestamp with time zone | When the row last changed. |

Held by the database:

- `ck_ownership_backup_differs`: `backup_id IS NULL OR backup_id <> primary_id`

### app.people

Everyone who can sign in. Eleven people in the demo agency.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `email` | text, unique | The sign in name. Unique. |
| `name` | text | The name shown in the console. |
| `role` | text | admin, ops_manager, account_manager, operator or finance. The role decides what the person may see and do. |
| `password_hash` | text, may be empty | A hash of the password. Empty for a demo person, who signs in with one press. |
| `active` | boolean | False stops the person from signing in and keeps their history. |
| `is_demo` | boolean | True for the seeded demo people. Only they can use the one press sign in. |
| `created_at` | timestamp with time zone | When the row was made. |

Held by the database:

- `ck_people_role`: `role IN ('admin', 'ops_manager', 'account_manager', 'operator', 'finance')`

### app.posting_plans

How many posts of one format an account should publish per day, from a day on.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `account_id` | bigint, refers to app.accounts | The account. |
| `format` | text | reel, story, video, post, spotlight, public_story or short. |
| `per_day` | smallint | Posts per day, 0 to 50. |
| `effective_from` | date | The first day the plan is in force. The plan of a day is the newest one that started on or before it. |

Held by the database:

- `ck_posting_plans_format`: `format IN ('reel', 'story', 'video', 'post', 'spotlight', 'public_story', 'short')`
- `ck_posting_plans_per_day_range`: `per_day BETWEEN 0 AND 50`
- One row per `(account_id, format, effective_from)`.

### app.posts

Posts the platforms listed for an account.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `account_id` | bigint, refers to app.accounts | The account. |
| `upstream_id` | text | The id the platform gave the post. Unique per account, so a post that is listed twice is stored once. |
| `format` | text | reel, story, video, post, spotlight, public_story or short. |
| `published_at` | timestamp with time zone | When it went out. |
| `day` | date | The agency day it went out on. |
| `seen_at` | timestamp with time zone | When a pull first saw it. |

Held by the database:

- `ck_posts_format`: `format IN ('reel', 'story', 'video', 'post', 'spotlight', 'public_story', 'short')`
- One row per `(account_id, upstream_id)`.

### app.reconciliation_breaks

A cell that does not agree with its controlling source, and what is being done about it. One open break per cell.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `kind` | text | revenue or clicks. |
| `creator_id` | bigint, refers to app.creators | The creator. |
| `account_id` | bigint, refers to app.accounts, may be empty | The account. Empty for revenue. |
| `day` | date | The agency day. |
| `sub_key` | text | The revenue type, or the word clicks. |
| `missing_ids` | jsonb | Event ids the controlling source has and we do not. |
| `extra_ids` | jsonb | Event ids we have and the controlling source does not. |
| `amount_diffs` | jsonb | Events both sides have, with different amounts. |
| `state` | text | open, repair_requested, failed or closed. |
| `opened_at` | timestamp with time zone | When the break opened. |
| `closed_at` | timestamp with time zone, may be empty | When both sides agreed again. |
| `repair_attempts` | integer | How many times a redelivery was asked for. |
| `last_repair_at` | timestamp with time zone, may be empty | When one was last asked for. |
| `correlation_id` | text, may be empty | Joins the break to the log lines of its repair. |

Held by the database:

- `ck_reconciliation_breaks_kind`: `kind IN ('revenue', 'clicks')`
- `ck_reconciliation_breaks_state`: `state IN ('open', 'repair_requested', 'failed', 'closed')`
- One row per `(kind, creator_id, COALESCE(account_id, 0), day, sub_key)` among rows where `state <> 'closed'`.

### app.releases

Every commit the service has started as.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `version` | text | The version it reported. |
| `commit` | text, unique | The commit. Unique. |
| `first_seen_at` | timestamp with time zone | When the service first started as this commit. |

### app.revenue_events

Money events from the subscription platform, as they arrived by webhook.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `event_id` | text, unique | The id the vendor gave the event. Unique, so the same event delivered five times is stored once. |
| `creator_id` | bigint, refers to app.creators | The creator. |
| `type` | text | new_subscription, renewal, tip, paid_message, paid_post, refund or chargeback. |
| `gross_cents` | bigint | What the fan paid, in cents. Negative for a refund or a chargeback. |
| `fee_cents` | bigint | The fee the platform keeps, in cents. |
| `net_cents` | bigint | gross_cents less fee_cents. A check holds that. |
| `currency` | text | USD. A check holds that. |
| `fan_ref` | text, may be empty | An opaque reference to the fan. Not a name. |
| `occurred_at` | timestamp with time zone | When it happened, by the clock of the vendor. |
| `day` | date | The agency day of occurred_at. |
| `received_at` | timestamp with time zone | When we stored it. |
| `inbox_id` | bigint, may be empty | The delivery it arrived in, when it arrived in one. |

Held by the database:

- `ck_revenue_events_currency`: `currency = 'USD'`
- `ck_revenue_events_net_is_gross_less_fee`: `net_cents = gross_cents - fee_cents`
- `ck_revenue_events_sign_follows_type`: `(type IN ('refund', 'chargeback') AND gross_cents < 0) OR (type NOT IN ('refund', 'chargeback') AND gross_cents > 0)`
- `ck_revenue_events_type`: `type IN ('new_subscription', 'renewal', 'tip', 'paid_message', 'paid_post', 'refund', 'chargeback')`

### app.schedules

What runs when. The scheduler queues a job when a schedule is due. Eighteen in the demo agency.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `name` | text, unique | The name of the schedule, for example posts.youtube. |
| `job_type` | text | The kind of job it queues. |
| `payload` | jsonb | The arguments of that job. |
| `integration` | text, may be empty | The vendor it talks to, when it talks to one. |
| `cron` | text | When it runs, as a cron line. |
| `timezone` | text | The time zone the cron line is read in. |
| `owner_id` | bigint, refers to app.people | Who owns it. |
| `backup_owner_id` | bigint, refers to app.people | Who owns it when the owner is out. |
| `runbook` | text | The page to read when it does not run. |
| `window_minutes` | integer | A good run has to exist within this many minutes of the due time, or the alert for a missed schedule opens. |
| `next_run_at` | timestamp with time zone | When it is due next. |
| `last_enqueued_at` | timestamp with time zone, may be empty | When it last queued a job. |
| `enabled` | boolean | False stops it without deleting it. |

### app.sessions

One row per signed in browser.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | text, key | A hash of the cookie value. The cookie itself is not stored, so reading this table does not yield a usable cookie. |
| `person_id` | bigint, refers to app.people | Who is signed in. |
| `created_at` | timestamp with time zone | When the person signed in. |
| `expires_at` | timestamp with time zone | After this the session signs nobody in. |
| `last_seen_at` | timestamp with time zone | The last request made with it. |

### app.sign_in_attempts

Every try to sign in with a password. The limit on wrong tries counts these.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `subject_hash` | text | A hash of the email that was tried. The email itself is not stored. |
| `at` | timestamp with time zone | When. |
| `ok` | boolean | Whether the try was right. |

### app.social_snapshots

What a platform reported for an account and a day.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `account_id` | bigint, refers to app.accounts | The account. |
| `day` | date | The agency day the numbers are for. |
| `followers` | bigint | Followers at the end of the day. |
| `views` | bigint | Views on that day. |
| `likes` | bigint | Likes on that day. |
| `pulled_at` | timestamp with time zone | When the platform was asked. |
| `run_id` | bigint, may be empty | The job run that pulled it. |
| `sane` | boolean | False when a value is negative or jumps in a way that cannot be right. The row is kept, and left out of every total until a person has looked. |
| `note` | text, may be empty | What the sanity check found. |

Held by the database:

- One row per `(account_id, day)`.

### app.statement_lines

The lines of a statement.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `statement_id` | bigint, refers to app.statements | The statement. |
| `event_id` | text | The id of the event the line is about. Events and lines are joined on it. |
| `creator_id` | bigint, refers to app.creators | The creator. |
| `type` | text | The same seven types as an event. |
| `gross_cents` | bigint | What the fan paid, in cents. |
| `fee_cents` | bigint | The fee of the platform, in cents. |
| `net_cents` | bigint | Gross less fee, in cents. |
| `occurred_at` | timestamp with time zone | When it happened. |

Held by the database:

- `ck_statement_lines_type`: `type IN ('new_subscription', 'renewal', 'tip', 'paid_message', 'paid_post', 'refund', 'chargeback')`
- One row per `(statement_id, event_id)`.

### app.statements

The daily statement of the subscription platform. The controlling source for revenue.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `day` | date | The agency day the statement covers. |
| `version` | integer | Starts at 1. A corrected statement for the same day gets the next number. |
| `current` | boolean | True for the version in force. One per day. |
| `row_count` | integer | How many lines it has. |
| `checksum` | text | A hash of the file as it was received. |
| `timezone` | text | The time zone the statement says its day is in. |
| `period_start` | timestamp with time zone | The first instant it covers. |
| `period_end` | timestamp with time zone | The first instant it no longer covers. |
| `received_at` | timestamp with time zone | When we stored it. |
| `source` | text | export when it was pulled through the interface of the vendor, portal when the browser job downloaded it. |
| `run_id` | bigint, may be empty | The job run that stored it. |

Held by the database:

- `ck_statements_row_count`: `row_count >= 0`
- `ck_statements_source`: `source IN ('export', 'portal')`
- One row per `(day, version)`.
- One row per `(day)` among rows where `current`.

### app.system_state

Small facts the processes share, one row per key: the last tick of the scheduler, the state of the history load, the model spend that was alerted, the statement job, the morning report and the sheet.

| Column | Type | Meaning |
| --- | --- | --- |
| `key` | text, key | The name of the fact. |
| `value` | jsonb | The fact. |
| `updated_at` | timestamp with time zone | When it was last written. |

### app.triage_notes

The first note on an alert: what is confirmed, what is not known, and one proposed action. One note per alert.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `alert_id` | bigint, unique, refers to app.alerts | The alert. |
| `created_at` | timestamp with time zone | When the note was written. |
| `written_by` | text | model or rules. |
| `floor_reason` | text, may be empty | Why the rules wrote it: no_key, over_budget, model_failed, redaction_refused, steps_exhausted, bad_note or cut_off. Empty when the model wrote it. |
| `status` | text | ready or needs_review. |
| `note` | jsonb | The note itself: the facts with their evidence, what is not known, a likely cause and the proposed action. |
| `note_hash` | text | A hash of the note. An approval is for the note with this hash and no other. |
| `facts_removed` | integer | How many facts the verifier took out because the stored value did not confirm them. |
| `flags` | jsonb | What the checks noticed about the draft, as short keys. |
| `steps` | integer | How many requests the model needed. |
| `action` | text | retry_job, replay_dead_letters, request_redelivery, pause_integration, ask_owner_to_reconnect or no_action. |
| `action_target` | text, may be empty | What the action is aimed at, as an evidence reference. |
| `action_state` | text | none, proposed, approved, done, failed or declined. |
| `action_result` | text, may be empty | What the worker reported after it ran the action. |
| `outcome` | text, may be empty | cleared or not_cleared: whether the alert was gone five minutes after the action. |
| `outcome_detail` | text, may be empty | One sentence about the outcome. |
| `outcome_at` | timestamp with time zone, may be empty | When the follow up looked. |

Held by the database:

- `ck_triage_notes_action`: `action IN ('retry_job', 'replay_dead_letters', 'request_redelivery', 'pause_integration', 'ask_owner_to_reconnect', 'no_action')`
- `ck_triage_notes_action_state`: `action_state IN ('none', 'proposed', 'approved', 'done', 'failed', 'declined')`
- `ck_triage_notes_outcome`: `outcome IS NULL OR outcome IN ('cleared', 'not_cleared')`
- `ck_triage_notes_status`: `status IN ('ready', 'needs_review')`
- `ck_triage_notes_written_by`: `written_by IN ('model', 'rules')`

## Functions, views and triggers

They are made in the migrations. The models do not know them.

| Name | Kind | Meaning |
| --- | --- | --- |
| `app.revenue_reconciliation(first_day, last_day)` | function | Events against the lines of the current statement, joined on the event id and counted per creator, day and type: how many on each side, the sums, how many are missing, extra or differ in amount. |
| `app.v_revenue_reconciliation` | view | The same for all days, for a person with a query window. |
| `app.click_reconciliation(first_day, last_day)` | function | Our clicks against the count of the link service, per account and day. |
| `app.v_click_reconciliation` | view | The same for all days. |
| `app.figure_grid(first_day, last_day)` | function | Every cell that should exist in a period: seven revenue types per creator and day, clicks per account and day, three social metrics per account and day. Nothing before the first day of a creator or an account. |
| `app.figure_cells(first_day, last_day)` | function | The grid joined to figure_status. A cell that was never written comes back as unverified with the reason that nothing has been pulled yet. Every total starts here, so a cell that is absent is counted as left out and never as zero. |
| `audit_log_append_only on app.audit_log` | trigger | Refuses every update and delete. |
| `health_incident_events_append_only on app.health_incident_events` | trigger | Refuses every update and delete. |

The table `app.alembic_version` holds one row: the migration the schema is at.

## Tables of the vendor side

The schema `upstream`. It belongs to the simulated vendors and holds what really
happened. The console never reads it. It reaches the vendors over HTTP, the way it
would reach real ones.

### upstream.deliveries

The outbox of the webhooks. A delivery stays here until the console has answered with success.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `delivery_id` | text | The id sent with the delivery. A fault can send the same one again. |
| `source` | text | subscriptions or links. |
| `kind` | text | live, redelivery or replay. |
| `shape` | text | The shape of the body, v1 or v2. A fault changes it. |
| `events` | jsonb | The events in it. |
| `due_at` | timestamp with time zone | When it should be sent. |
| `status` | text | pending, sent or failed. |
| `attempts` | integer | How many times it was sent. |
| `last_status` | integer, may be empty | The last answer of the console, as a status code. |
| `sent_at` | timestamp with time zone, may be empty | When it was last sent. |

### upstream.faults

The fault switches: what is broken, how badly, from when to when.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | bigint, key | Key. |
| `integration` | text | The vendor that is broken. |
| `kind` | text | The kind of fault. |
| `strength` | integer | How badly, from 1. |
| `params` | jsonb | More about the fault. |
| `starts_at` | timestamp with time zone | When it starts. |
| `ends_at` | timestamp with time zone | When it ends by itself. |
| `cleared_at` | timestamp with time zone, may be empty | When a person ended it early. |
| `created_by` | text | Who switched it on. |

### upstream.generated_days

The days the simulator has generated. A day is generated once.

| Column | Type | Meaning |
| --- | --- | --- |
| `day` | date, key | The day. |

### upstream.link_clicks

Every click that really happened. The summary of the link service is counted from these.

| Column | Type | Meaning |
| --- | --- | --- |
| `event_id` | text, key | The id of the click. |
| `link_ref` | text | The link, which stands for one account. |
| `occurred_at` | timestamp with time zone | When it happened. |
| `day` | date | The day it happened on. |

### upstream.lost_events

Events the vendor can no longer deliver again. They are still in the truth and in the statement.

| Column | Type | Meaning |
| --- | --- | --- |
| `event_id` | text, key | The id of the event. |

### upstream.posts

Every post that really went out.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | text, key | The id of the post. |
| `account_ref` | text | The account. |
| `format` | text | The format. |
| `published_at` | timestamp with time zone | When it went out. |

### upstream.revenue_events

Every money event that really happened. The statement is written from these.

| Column | Type | Meaning |
| --- | --- | --- |
| `event_id` | text, key | The id of the event. |
| `creator_ref` | text | The creator. |
| `type` | text | The revenue type. |
| `gross_cents` | bigint | What the fan paid, in cents. |
| `fan_ref` | text | An opaque reference to the fan. |
| `occurred_at` | timestamp with time zone | When it happened. |
| `day` | date | The day it happened on. |

### upstream.sim_state

Small facts of the simulator, one row per key: the world it was built from, how far each vendor has emitted, the last tick of the emitter.

| Column | Type | Meaning |
| --- | --- | --- |
| `key` | text, key | The name of the fact. |
| `value` | jsonb | The fact. |

### upstream.social_days

What really happened on each account and day.

| Column | Type | Meaning |
| --- | --- | --- |
| `account_ref` | text, key | The account. |
| `day` | date, key | The day. |
| `followers` | bigint | Followers at the end of the day. |
| `views` | bigint | Views on that day. |
| `likes` | bigint | Likes on that day. |

### upstream.statement_publications

When the statement for a day becomes available. A late statement moves this.

| Column | Type | Meaning |
| --- | --- | --- |
| `day` | date, key | The day. |
| `publish_at` | timestamp with time zone | When the statement is out. |

### upstream.tokens

The access tokens the vendors have handed out.

| Column | Type | Meaning |
| --- | --- | --- |
| `token_hash` | text, key | A hash of the token. |
| `integration` | text | The vendor. |
| `expires_at` | timestamp with time zone | When it runs out. |
| `revoked` | boolean | True when a fault or a new sign in ended it early. |
