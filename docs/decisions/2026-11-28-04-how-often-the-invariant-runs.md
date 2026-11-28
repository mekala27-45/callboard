# The invariant runs 200 schedules on a pull request, 50 on main, 2000 at night

Date: 28 November 2026

## Context

The property test replays random fault schedules and checks the one rule after each: a number is verified against its controlling source, or it says that it is not. More schedules find more. They also take longer, and a deploy waits for every check on the commit.

## Decision

- 200 schedules on every pull request. This is the number the plan asks for.
- 50 on the push to main. The merge commit has the same tree as the pull request that just passed 200, so this is a second look and not the first.
- 2000 every night, in its own workflow.

The seed prints on failure, so a failing schedule can be run again alone.

## Risk

Two pull requests merged one after the other meet on main with only 50 schedules. The nightly run is the answer to that.
