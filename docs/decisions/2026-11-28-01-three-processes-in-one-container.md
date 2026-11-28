# Three processes in one container, each with its own entry module

Date: 28 November 2026

## Context

The web service, the worker and the emitter of the simulated vendors run on one 512 MB instance. The first start of the real processes failed in a way no test had shown: every job ended with "No handler is registered". The worker had been started with `python -m callboard.queue.worker`. Python then loads that file twice, once as `__main__` and once under its real name. The handlers registered in one copy and the loop ran in the other. 217 tests had passed, because all of them drive the worker as an object.

The same run showed two more things. The worker started before the web process was listening, and the simulated vendors are mounted in the web process. And the supervisor used 98 MB, only because it imported the boot code.

## Options

1. Keep running library files with `-m` and import the handlers in both copies.
2. Give each process a package entry module (`callboard/queue/__main__.py` and its siblings) and keep library files free of a main block.
3. One process with threads for all three jobs.

## Decision

Option 2. A supervisor runs the boot step as a short process of its own, starts the web process, waits for its port, then starts the worker and the emitter. If one of them stops, the supervisor stops the others and exits, and the host starts a fresh container.

`tests/integration/test_processes.py` starts the worker as a program, the way the container does. Another test checks that the supervisor imports none of the heavy libraries. It now uses 16 MB, and the four processes together stay under 300 MB through a full first load.

## Risk

One stopped process restarts all three. That costs a few seconds of web traffic for a worker fault. It is accepted for the simpler rule: the container is either whole or gone.
