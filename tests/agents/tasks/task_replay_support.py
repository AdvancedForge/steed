"""A time zone set for a while, for tests that show task times."""

import os
import time
from contextlib import contextmanager
from unittest.mock import patch


@contextmanager
def local_zone(name):
    """This computer's time zone, for a while."""
    try:
        with patch.dict(os.environ, {"TZ": name}):
            time.tzset()
            yield
    finally:
        time.tzset()
