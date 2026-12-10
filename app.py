"""Run the dashboard with ``streamlit run app.py`` from the repository root.

Works with or without ``pip install -e .``: if the package is not installed,
``src/`` is added to the import path first.
"""

import sys
from pathlib import Path

try:
    import basket_analytics  # noqa: F401
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from basket_analytics.frontend.app import main  # noqa: E402

# Streamlit re-runs this file on every interaction; the import above is cached,
# so main() must be called here rather than at import time.
main()
