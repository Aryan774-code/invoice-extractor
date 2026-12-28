"""Allow ``python -m invoice_extractor``."""

from invoice_extractor.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
