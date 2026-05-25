#!/usr/bin/env python
"""Run etabs_api tests.

Usage:
    python run_tests.py [--unit] [--integration] [--coverage] [--test-file path]
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Run etabs_api tests")
    parser.add_argument("--unit", action="store_true", help="Run unit tests only")
    parser.add_argument("--integration", action="store_true", help="Run integration tests")
    parser.add_argument("--coverage", action="store_true", help="Generate coverage report")
    parser.add_argument("--test-file", type=str, help="Run a specific test file")
    args = parser.parse_args()

    test_path = Path(__file__).parent
    cmd = [sys.executable, "-m", "pytest", "-v", "--tb=short"]

    if args.coverage:
        cmd.extend(["--cov=../src/etabs_api", "--cov-report=html", "--cov-report=term"])

    if args.unit:
        cmd.extend(["-m", "unit"])
    elif args.integration:
        cmd.extend(["-m", "integration"])

    if args.test_file:
        cmd.append(args.test_file)
    else:
        cmd.append(str(test_path))

    completed = subprocess.run(cmd, cwd=str(test_path), check=False)
    sys.exit(completed.returncode)


if __name__ == "__main__":
    main()
