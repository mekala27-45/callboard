"""The worker process: python -m callboard.queue

The entry point lives here and not at the bottom of worker.py for a reason. Run as a script,
worker.py is loaded twice, once as __main__ and once under its real name. The handlers then
register in a table that the running copy never reads, and every job fails with no handler.
"""

import sys

from callboard.queue.worker import main

sys.exit(main())
