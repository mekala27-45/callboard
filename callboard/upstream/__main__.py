"""The simulator's emitter process: python -m callboard.upstream

Kept out of emitter.py for the same reason the worker has its own entry module: a module run
as a script is loaded twice.
"""

from callboard.upstream.emitter import main

main()
