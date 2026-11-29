"""Who may do what. The matrix is data, and a test walks every role against every action."""

from __future__ import annotations

from enum import StrEnum

from callboard.domain.terms import Role


class Action(StrEnum):
    VIEW_TODAY = "view_today"
    VIEW_PORTFOLIO = "view_portfolio"
    VIEW_CREATOR = "view_creator"
    VIEW_REVENUE = "view_revenue"
    VIEW_SYSTEMS = "view_systems"
    VIEW_AUDIT = "view_audit"
    ACK_ALERT = "ack_alert"
    RESOLVE_ALERT = "resolve_alert"
    RUN_JOB = "run_job"
    REPLAY = "replay"
    RECONNECT = "reconnect"
    RETRY_REPAIR = "retry_repair"
    USE_CHAOS = "use_chaos"
    VIEW_ACCOUNTS = "view_accounts"
    MANAGE_OWNERSHIP = "manage_ownership"
    VIEW_HEALTH = "view_health"
    REPORT_HEALTH = "report_health"
    MANAGE_HEALTH = "manage_health"
    VIEW_REPORTS = "view_reports"
    EXPORT = "export"
    APPROVE_ACTION = "approve_action"
    RECORD_DRILL = "record_drill"


class Scope(StrEnum):
    ALL = "all"  # every creator and account
    MANAGED = "managed"  # the creators this account manager manages
    ASSIGNED = "assigned"  # the accounts this operator owns or backs up


_EVERYTHING = frozenset(Action)

MATRIX: dict[Role, frozenset[Action]] = {
    Role.ADMIN: _EVERYTHING,
    # Breaking things on purpose stays with the admin.
    Role.OPS_MANAGER: _EVERYTHING - {Action.USE_CHAOS},
    Role.ACCOUNT_MANAGER: frozenset(
        {
            Action.VIEW_TODAY,
            Action.VIEW_PORTFOLIO,
            Action.VIEW_CREATOR,
            Action.VIEW_REVENUE,
            Action.VIEW_SYSTEMS,
            Action.ACK_ALERT,
            Action.VIEW_ACCOUNTS,
            Action.VIEW_HEALTH,
            Action.REPORT_HEALTH,
            Action.MANAGE_HEALTH,
            Action.VIEW_REPORTS,
            Action.EXPORT,
            Action.RECORD_DRILL,
        }
    ),
    # Operators post. They see what is due on their accounts and never see revenue. They are
    # the first to notice trouble with an account, so they may report it. Moving an incident
    # along, and who owns which account, stay with the managers.
    Role.OPERATOR: frozenset(
        {
            Action.VIEW_TODAY,
            Action.VIEW_CREATOR,
            Action.VIEW_ACCOUNTS,
            Action.VIEW_HEALTH,
            Action.REPORT_HEALTH,
        }
    ),
    # Finance sees revenue for every creator and nothing about integrations or credentials.
    Role.FINANCE: frozenset(
        {
            Action.VIEW_PORTFOLIO,
            Action.VIEW_CREATOR,
            Action.VIEW_REVENUE,
            Action.ACK_ALERT,
            Action.RETRY_REPAIR,
            Action.VIEW_REPORTS,
            Action.EXPORT,
        }
    ),
}

SCOPES: dict[Role, Scope] = {
    Role.ADMIN: Scope.ALL,
    Role.OPS_MANAGER: Scope.ALL,
    Role.FINANCE: Scope.ALL,
    Role.ACCOUNT_MANAGER: Scope.MANAGED,
    Role.OPERATOR: Scope.ASSIGNED,
}


def allows(role: str, action: Action) -> bool:
    try:
        return action in MATRIX[Role(role)]
    except ValueError:
        return False


def scope_of(role: str) -> Scope:
    return SCOPES[Role(role)]
