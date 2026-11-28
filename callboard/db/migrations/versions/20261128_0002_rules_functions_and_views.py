"""rules, functions and views

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-28 12:58:20

What tables alone cannot say: the audit log is append only, the reconciliation is one query,
and a roll up starts from the cells that should exist, not from the cells that happen to.
"""

from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


AUDIT_APPEND_ONLY = """
CREATE FUNCTION app.audit_log_is_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append only';
END
$$;

CREATE TRIGGER audit_log_append_only
BEFORE UPDATE OR DELETE ON app.audit_log
FOR EACH ROW EXECUTE FUNCTION app.audit_log_is_append_only();
"""

# Events against the lines of the current statement, joined by event id and counted per
# creator, day and type. A cell matches only when nothing is missing, nothing is extra and
# no amount differs.
REVENUE_RECONCILIATION = """
CREATE FUNCTION app.revenue_reconciliation(first_day date, last_day date)
RETURNS TABLE (
    creator_id bigint, day date, type text,
    event_count bigint, event_gross bigint, event_net bigint,
    line_count bigint, line_gross bigint, line_net bigint,
    missing_count bigint, extra_count bigint, amount_diff_count bigint
)
LANGUAGE sql STABLE AS $$
    SELECT
        COALESCE(e.creator_id, l.creator_id),
        COALESCE(e.day, l.day),
        COALESCE(e.type, l.type),
        count(e.event_id),
        COALESCE(sum(e.gross_cents), 0)::bigint,
        COALESCE(sum(e.net_cents), 0)::bigint,
        count(l.event_id),
        COALESCE(sum(l.gross_cents), 0)::bigint,
        COALESCE(sum(l.net_cents), 0)::bigint,
        count(*) FILTER (WHERE e.event_id IS NULL),
        count(*) FILTER (WHERE l.event_id IS NULL),
        count(*) FILTER (WHERE e.gross_cents <> l.gross_cents)
    FROM (
        SELECT event_id, creator_id, day, type, gross_cents, net_cents
        FROM app.revenue_events
        WHERE day BETWEEN first_day AND last_day
    ) e
    FULL OUTER JOIN (
        SELECT sl.event_id, sl.creator_id, s.day, sl.type, sl.gross_cents, sl.net_cents
        FROM app.statement_lines sl
        JOIN app.statements s ON s.id = sl.statement_id AND s.current
        WHERE s.day BETWEEN first_day AND last_day
    ) l ON l.event_id = e.event_id
    GROUP BY 1, 2, 3
$$;

CREATE VIEW app.v_revenue_reconciliation AS
SELECT * FROM app.revenue_reconciliation(DATE '2000-01-01', DATE '2100-01-01');
"""

CLICK_RECONCILIATION = """
CREATE FUNCTION app.click_reconciliation(first_day date, last_day date)
RETURNS TABLE (
    account_id bigint, day date, event_count bigint, summary_count integer,
    summary_pulled_at timestamptz
)
LANGUAGE sql STABLE AS $$
    SELECT
        COALESCE(c.account_id, s.account_id),
        COALESCE(c.day, s.day),
        COALESCE(c.clicks, 0),
        s.clicks,
        s.pulled_at
    FROM (
        SELECT account_id, day, count(*) AS clicks
        FROM app.link_clicks
        WHERE day BETWEEN first_day AND last_day
        GROUP BY account_id, day
    ) c
    FULL OUTER JOIN (
        SELECT account_id, day, clicks, pulled_at
        FROM app.link_summaries
        WHERE day BETWEEN first_day AND last_day
    ) s ON s.account_id = c.account_id AND s.day = c.day
$$;

CREATE VIEW app.v_click_reconciliation AS
SELECT * FROM app.click_reconciliation(DATE '2000-01-01', DATE '2100-01-01');
"""

# Every cell that should exist for a period. A roll up that started from figure_status alone
# would treat a cell that was never written as if it were not part of the total.
FIGURE_GRID = """
CREATE FUNCTION app.figure_grid(first_day date, last_day date)
RETURNS TABLE (kind text, creator_id bigint, account_id bigint, day date, sub_key text)
LANGUAGE sql STABLE AS $$
    SELECT 'revenue', c.id, NULL::bigint, GREATEST(first_day, c.start_date) + n, k.sub_key
    FROM app.creators c
    CROSS JOIN LATERAL generate_series(0, last_day - GREATEST(first_day, c.start_date)) AS n
    CROSS JOIN (VALUES ('new_subscription'), ('renewal'), ('tip'), ('paid_message'),
                       ('paid_post'), ('refund'), ('chargeback')) AS k(sub_key)
    UNION ALL
    SELECT 'clicks', a.creator_id, a.id, GREATEST(first_day, a.opened_on) + n, 'clicks'
    FROM app.accounts a
    CROSS JOIN LATERAL generate_series(0, last_day - GREATEST(first_day, a.opened_on)) AS n
    UNION ALL
    SELECT 'social', a.creator_id, a.id, GREATEST(first_day, a.opened_on) + n, k.sub_key
    FROM app.accounts a
    CROSS JOIN LATERAL generate_series(0, last_day - GREATEST(first_day, a.opened_on)) AS n
    CROSS JOIN (VALUES ('followers'), ('views'), ('likes')) AS k(sub_key)
$$;

CREATE FUNCTION app.figure_cells(first_day date, last_day date)
RETURNS TABLE (
    kind text, creator_id bigint, account_id bigint, day date, sub_key text,
    status text, reason text, value bigint, value_net bigint, count integer,
    source text, pulled_at timestamptz, run_id bigint, checked_at timestamptz,
    restated_at timestamptz
)
LANGUAGE sql STABLE AS $$
    SELECT
        g.kind, g.creator_id, g.account_id, g.day, g.sub_key,
        COALESCE(f.status, 'unverified'),
        COALESCE(f.reason, 'Nothing has been pulled for this day yet.'),
        f.value, f.value_net, f.count,
        COALESCE(f.source, 'none'),
        f.pulled_at, f.run_id, f.checked_at, f.restated_at
    FROM app.figure_grid(first_day, last_day) g
    LEFT JOIN app.figure_status f
        ON f.kind = g.kind
        AND f.creator_id = g.creator_id
        AND COALESCE(f.account_id, 0) = COALESCE(g.account_id, 0)
        AND f.day = g.day
        AND f.sub_key = g.sub_key
$$;
"""

SEARCH = """
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE INDEX ix_creators_display_name_trgm ON app.creators USING gin (display_name gin_trgm_ops);
CREATE INDEX ix_accounts_handle_trgm ON app.accounts USING gin (handle gin_trgm_ops);
CREATE INDEX ix_people_name_trgm ON app.people USING gin (name gin_trgm_ops);
"""


def upgrade() -> None:
    op.execute(AUDIT_APPEND_ONLY)
    op.execute(REVENUE_RECONCILIATION)
    op.execute(CLICK_RECONCILIATION)
    op.execute(FIGURE_GRID)
    op.execute(SEARCH)


def downgrade() -> None:
    op.execute(
        """
        DROP INDEX app.ix_people_name_trgm;
        DROP INDEX app.ix_accounts_handle_trgm;
        DROP INDEX app.ix_creators_display_name_trgm;
        DROP FUNCTION app.figure_cells(date, date);
        DROP FUNCTION app.figure_grid(date, date);
        DROP VIEW app.v_click_reconciliation;
        DROP FUNCTION app.click_reconciliation(date, date);
        DROP VIEW app.v_revenue_reconciliation;
        DROP FUNCTION app.revenue_reconciliation(date, date);
        DROP TRIGGER audit_log_append_only ON app.audit_log;
        DROP FUNCTION app.audit_log_is_append_only();
        """
    )
