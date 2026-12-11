"""`demo-frontend` script: `streamlit run` the bundled app. Extra arguments go to Streamlit
and win over the defaults, e.g. `uv run demo-frontend --server.port 8600`."""

from __future__ import annotations

import sys
from pathlib import Path

APP = Path(__file__).with_name("streamlit_app.py")


def main() -> None:
    from streamlit.web import cli as stcli

    sys.argv = [
        "streamlit",
        "run",
        str(APP),
        "--server.port",
        "8501",
        "--server.headless",
        "true",
        "--browser.gatherUsageStats",
        "false",
        *sys.argv[1:],
    ]
    sys.exit(stcli.main())


if __name__ == "__main__":
    main()
