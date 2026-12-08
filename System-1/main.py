"""Backwards-compatible entry point. Use `python run.py` directly."""

from run import main

if __name__ == "__main__":
    raise SystemExit(main())
