"""The web process: python -m callboard.web

Uvicorn is started from code so that it leaves the logging setup alone. Its own lines then
come out as JSON, like every other line the service writes.
"""

import os

import uvicorn

from callboard.log import configure_logging


def main() -> None:
    configure_logging()
    uvicorn.run(
        "callboard.asgi:create_app",
        factory=True,
        # Every address by default, which a container needs. On a machine of your own, set
        # HOST=127.0.0.1: in demo mode anyone who can reach the port signs in with one press.
        host=os.environ.get("HOST") or "0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips="*",
        access_log=False,
        log_config=None,
    )


main()
