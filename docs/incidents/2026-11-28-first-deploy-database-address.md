# The first deploy failed, and part of a password reached the host log

Date: 28 November 2026. Times are Eastern.

## What happened

The first deploy to the host built and then never came up. The service could not reach its database, gave up after two minutes, and the host restarted it into the same failure. While it failed, the error text of the database driver put the tail of the database password into the host log.

Nobody was using the service. It had never been live.

## Timeline

| Time | Event |
| --- | --- |
| 18:09:58 | The host starts the first deploy, from commit 12d8814. |
| 18:13:09 | Boot gives up after 24 tries. The driver error is printed with a traceback. The host marks the deploy failed, 3 minutes 12 seconds after its start, and restarts the instance. |
| 18:13:14 | The restarted instance begins to wait for the database again. |
| 18:14 | The host log is read. The cause is found in the driver error. |
| 18:18 | The owner resets the database password and saves the new address on the host. That starts a second deploy. |
| 18:18:56 | `boot.done` on the second deploy. |
| 18:19:26 | `/status` on the live address answers 200 with version 0.1.0 and commit 12d8814. |
| 18:22 | The smoke test passes against the live address. |

## Confirmed facts

- The image was fine. The same image had passed the smoke test and the browser tests in CI, on an empty database.
- The database password held an @.
- A database address uses @ to divide the password from the host. The address parser splits at the first @ it finds. So the password ended early, and the rest of it became the beginning of the host name.
- The driver could not resolve that host name and said so, quoting it. The quote held the tail of the password, followed by the real host.
- Boot let that error through as an uncaught exception, so the text went to the host log with a traceback.
- The log of the host is readable by the members of its workspace.
- The password was replaced about five minutes after the line was printed. The old one opens nothing now.

## Unknowns

- Whether the old password was in use anywhere else. That is for its owner to check, and he was told.
- The member list of the host workspace was not checked.

## Cause

Two things had to be true together.

1. The setup steps asked for a generated password and did not say why a hand made one can break the address. A password with an @ is an ordinary password.
2. The service trusted the address it was given and trusted the driver to describe a failure. A driver message quotes the host and the user of the address. With a broken address, other things stand in those places.

The log scan in the test suite did not catch this. It scans the lines the service writes. This line was written by the Python runtime, for an exception nothing caught.

## Fix

- The password was reset to letters and digits, and the address saved again. This is the fix that brought the service up.
- The service now reads the address before anything connects with it. An address with white space, with the placeholder still in it, or with something in the place of the host that no host name can hold is refused, with a message that says what to change and quotes no part of the address.
- When the database cannot be reached, boot now ends with one log line that gives the meaning of the driver error in fixed words: the host name does not resolve, the user or the password was refused, nothing listens there, no free connection, no answer in time. The text of the driver is not logged and no traceback is printed.
- `docs/environments.md` says what the password may hold and why.

## Proof of recovery

- `/status` on the live address: version 0.1.0, commit 12d8814, at 18:19:26.
- The smoke test at 18:22: health, release, readiness, sign in, a roll up of 138 figures with the whole contract on each, freshness of 7 integrations, sign out. All passed.
- A test starts boot with an address of the same shape, made of invented values. It ends with exit code 2 and one log line, with no traceback and no part of the address in anything it printed.

## Follow ups

- Done: the two changes to the service, with their tests.
- Open: the same care for the run log. A job that fails on a database error stores the first 500 characters of the driver message, and the Systems page shows them. With a readable address that message names the host and the user and no secret. It is still text that the service did not write.
- Open: a runbook for a leaked secret.
