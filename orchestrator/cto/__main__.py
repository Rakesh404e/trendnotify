"""TrendNotify CTO Module Entrypoint.

Allows running:
    python3 -m orchestrator.cto [args]
"""
import sys
from orchestrator.cto.cli import main

if __name__ == "__main__":
    sys.exit(main())
