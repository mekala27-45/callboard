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
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "8000")),
        proxy_headers=True,
        forwarded_allow_ips="*",
        access_log=False,
        log_config=None,
    )


main()
