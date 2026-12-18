"""Emit startup milestones before application logging is configured."""

import sys
import time

_started = time.monotonic()


def mark(stage):
    timestamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    print(
        f"{timestamp} STIG startup +{time.monotonic() - _started:.3f}s {stage}",
        file=sys.stderr,
        flush=True,
    )


mark("package imports begin")
