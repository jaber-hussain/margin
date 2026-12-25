"""Shared, on-demand NumPy import for audio processing and semantic search."""

import os

# OpenBLAS allocates a large worker pool even for small vector operations.
# Respect explicit tuning and avoid passing our default on to other tools.
_use_default = "OPENBLAS_NUM_THREADS" not in os.environ
if _use_default:
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
try:
    import numpy as np
finally:
    if _use_default:
        os.environ.pop("OPENBLAS_NUM_THREADS", None)
