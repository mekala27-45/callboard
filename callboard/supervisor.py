"""One container, three processes: the web service, the worker and the simulator's emitter.

If any of them stops, the supervisor stops the others and exits, and the host starts a fresh
container. That is simpler to reason about than three services, and it fits one small instance.

Boot runs first, as a process of its own that exits when it is done. The supervisor then only
watches, so it imports nothing heavy and stays small: on a 512 MB instance the 80 MB that the
database and web libraries cost in every process that loads them is worth saving here.

The web process starts next. The simulated vendors are mounted in it, so a worker that
started earlier would spend its first seconds failing against a port nobody listens on.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import subprocess
import sys
import threading
import time

from callboard.log import configure_logging, event

logger = logging.getLogger("callboard.supervisor")

WEB_START_SECONDS = 90.0


def port() -> int:
    return int(os.environ.get("PORT", "8000"))


def commands() -> dict[str, list[str]]:
    """Each process is a package with its own entry module, never a library file run as a
    script. See callboard/queue/__main__.py for what goes wrong otherwise."""
    python = sys.executable
    return {
        "web": [python, "-m", "callboard.web"],
        "worker": [python, "-m", "callboard.queue"],
        "emitter": [python, "-m", "callboard.upstream"],
    }


def listening(number: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", number), timeout=1.0):
            return True
    except OSError:
        return False


def wait_for_web(web: subprocess.Popen[bytes], stop: threading.Event) -> bool:
    """True once the web process accepts connections. False if it died or took too long."""
    deadline = time.monotonic() + WEB_START_SECONDS
    while time.monotonic() < deadline and not stop.is_set():
        if web.poll() is not None:
            return False
        if listening(port()):
            return True
        stop.wait(0.25)
    return False


def main() -> int:
    configure_logging()
    booted = subprocess.run([sys.executable, "-m", "callboard.boot"], check=False)
    if booted.returncode != 0:
        event(logger, "supervisor.boot_failed", logging.ERROR, code=booted.returncode)
        return booted.returncode
    stop = threading.Event()
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: stop.set())

    every = commands()
    children = {"web": subprocess.Popen(every["web"])}
    code = 0
    if wait_for_web(children["web"], stop):
        for name in ("worker", "emitter"):
            children[name] = subprocess.Popen(every[name])
        event(logger, "supervisor.started", processes=sorted(children))
        while not stop.wait(1.0):
            ended = {
                name: child.returncode
                for name, child in children.items()
                if child.poll() is not None
            }
            if ended:
                event(logger, "supervisor.process_ended", logging.ERROR, ended=ended)
                code = next(iter(ended.values())) or 1
                break
    elif not stop.is_set():
        event(logger, "supervisor.web_did_not_start", logging.ERROR)
        code = 1

    for child in children.values():
        if child.poll() is None:
            child.terminate()
    for child in children.values():
        try:
            child.wait(timeout=20)
        except subprocess.TimeoutExpired:
            child.kill()
    event(logger, "supervisor.stopped", code=code)
    return code


if __name__ == "__main__":
    sys.exit(main())
