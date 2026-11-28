"""the cell grid scales with the period

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-28 14:38:13

Measured with ninety days of history loaded: a thirty day roll up took 400 ms, and most of it
was Postgres sorting the whole figure_status table on disk for a merge join. Two causes.

The grid called generate_series once per creator and per account with a bound taken from the
row. The planner cannot size that and assumes 1000 rows each time, so it expected a grid of
about a million rows. And nothing told it that only cells inside the period can match.

The grid is now built from one calendar whose size is known when the query is planned, and
the join carries the day range, so the cells are read through the index on day. The same
roll up takes 49 ms, and the cost follows the length of the period, not the age of the table.
Both functions return exactly the rows they returned before.
"""

from __future__ import annotations

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

CELLS_HEAD = """
CREATE OR REPLACE FUNCTION app.figure_cells(first_day date, last_day date)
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
"""

CELLS_TAIL = """
        f.kind = g.kind
        AND f.creator_id = g.creator_id
        AND COALESCE(f.account_id, 0) = COALESCE(g.account_id, 0)
        AND f.day = g.day
        AND f.sub_key = g.sub_key
$$;
"""

GRID_FROM_ONE_CALENDAR = """
CREATE OR REPLACE FUNCTION app.figure_grid(first_day date, last_day date)
RETURNS TABLE (kind text, creator_id bigint, account_id bigint, day date, sub_key text)
LANGUAGE sql STABLE AS $$
    WITH days AS (
        SELECT first_day + n AS day FROM generate_series(0, last_day - first_day) AS n
    )
    SELECT 'revenue', c.id, NULL::bigint, d.day, k.sub_key
    FROM app.creators c
    JOIN days d ON d.day >= c.start_date
    CROSS JOIN (VALUES ('new_subscription'), ('renewal'), ('tip'), ('paid_message'),
                       ('paid_post'), ('refund'), ('chargeback')) AS k(sub_key)
    UNION ALL
    SELECT 'clicks', a.creator_id, a.id, d.day, 'clicks'
    FROM app.accounts a
    JOIN days d ON d.day >= a.opened_on
    UNION ALL
    SELECT 'social', a.creator_id, a.id, d.day, k.sub_key
    FROM app.accounts a
    JOIN days d ON d.day >= a.opened_on
    CROSS JOIN (VALUES ('followers'), ('views'), ('likes')) AS k(sub_key)
$$;
"""

GRID_PER_ROW_SERIES = """
CREATE OR REPLACE FUNCTION app.figure_grid(first_day date, last_day date)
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
"""


def upgrade() -> None:
    op.execute(GRID_FROM_ONE_CALENDAR)
    op.execute(CELLS_HEAD + "        ON f.day BETWEEN first_day AND last_day AND" + CELLS_TAIL)


def downgrade() -> None:
    op.execute(CELLS_HEAD + "        ON" + CELLS_TAIL)
    op.execute(GRID_PER_ROW_SERIES)
