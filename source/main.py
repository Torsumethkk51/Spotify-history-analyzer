r"""Main entrypoint for Seesong (test_feature branch folder).

Can be run either from the project root:
    .\.venv\Scripts\python.exe test_feature\main.py
or from inside test_feature/:
    cd test_feature
    ..\.venv\Scripts\python.exe main.py
"""
import sys
from pathlib import Path

# Ensure test_feature/ takes precedence over the root folder regardless of working directory
_HERE = str(Path(__file__).resolve().parent)
if _HERE not in sys.path or sys.path[0] != _HERE:
    sys.path.insert(0, _HERE)

from ui.app import main

if __name__ == "__main__":
    main()
