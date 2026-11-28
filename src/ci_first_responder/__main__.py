"""Allow `python -m ci_first_responder ...`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
