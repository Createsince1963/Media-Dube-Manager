"""Entry script of the frozen Windows application."""
import os
import sys

# A windowed exe has no console streams.
for name in ("stdout", "stderr"):
    if getattr(sys, name) is None:
        setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))

from app.main import main  # noqa: E402

sys.exit(main())
