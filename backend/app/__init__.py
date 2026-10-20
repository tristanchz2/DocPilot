"""Application package.

Logging is configured here, not only in ``main.py``'s lifespan. Anything that imports the
package — a maintenance script, a background worker, a test harness — then gets the same
handlers, instead of silently dropping every ``logger.info`` because no handler was ever
installed. ``setup_logging`` is idempotent and stays quiet under pytest.
"""
from .core.logging_config import setup_logging

setup_logging()
