# A vendor refuses our token, on the live site

Date: 28 November 2026, 19:41 Eastern. Run against the live address, signed in as the demo admin, through the same routes the pages use.

## What was done

The token expiry fault was started for YouTube at strength 2, for five minutes, and the schedule `posts.youtube` was run at once instead of waiting for its next turn.

## Timeline

| Seconds after the start | What happened |
| ---: | --- |
| 1 | The fault is on. The pull is queued. |
| 6 | Systems: YouTube says needs reconnect. |
| 57 | An alert is open: YouTube needs to be reconnected. Owner Dana Whitlock, backup Avery Lindholm, runbook integration-reconnect. |
| 57 | The alert has its first note. It was written from the rules, because no model key is set on this deployment. Three facts, each with the stored values behind it. Proposed action: ask the owner to reconnect. |
| 57 | The fault is cleared by hand, as the runbook allows. |
| 58 | Reconnect answers: YouTube is connected. Its pulls are queued. |
| 121 | The alert has resolved by itself. Nobody closed it. |

The live site reported no open alert afterwards, and the commit it ran was 861f79f.

## What it showed

- The lamp turned within six seconds of the refused pull.
- The alert took up to a minute, because the rules are checked once a minute. That is the design, and the number to tell people who ask how fast an alert is.
- The alert cleared within about a minute of the fix, for the same reason.
- No model was called. The note said so itself. The model path has still not made a call with a real key.

## What was not looked at

The board for today was not read during the drill, so this run does not show that the YouTube posts said cannot confirm. The browser test in CI checks that on every build.
