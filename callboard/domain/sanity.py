"""Checks a social snapshot before it is believed."""

from __future__ import annotations

# A real account does not lose or gain half its followers in a day. Below this size the
# share swings too easily to mean anything.
JUMP_LIMIT = 0.5
JUMP_FLOOR = 1_000


def social_problem(
    *, followers: int, views: int, likes: int, previous_followers: int | None
) -> str | None:
    """A sentence saying what looks wrong, or None when the snapshot is believable.

    A snapshot with a problem is kept and flagged. It stays unverified until a person has
    looked at it, and it is left out of every total until then.
    """
    for name, value in (("Followers", followers), ("Views", views), ("Likes", likes)):
        if value < 0:
            return f"{name} came back negative ({value:,})."
    if previous_followers is not None and previous_followers >= JUMP_FLOOR:
        change = abs(followers - previous_followers) / previous_followers
        if change > JUMP_LIMIT:
            return (
                f"Followers went from {previous_followers:,} to {followers:,} in one day. "
                "That needs a look."
            )
    return None
