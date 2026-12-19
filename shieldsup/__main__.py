"""Launch the local Streamlit dashboard."""

import argparse
import os
import subprocess
import sys
from pathlib import Path

from shieldsup.service import default_data_dir


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the shieldsup dashboard")
    parser.add_argument("--data-dir", type=Path, default=default_data_dir())
    parser.add_argument("--port", type=int, default=8081)
    parser.add_argument("--host", default="localhost")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    environment = {**os.environ, "SHIELDSUP_DATA_DIR": str(args.data_dir.resolve())}
    return subprocess.call([sys.executable, "-m", "streamlit", "run",
                            str(Path(__file__).with_name("dashboard.py")), "--server.port", str(args.port),
                            "--server.address", args.host, "--server.headless", "true",
                            "--browser.gatherUsageStats", "false"], env=environment)


if __name__ == "__main__":
    sys.exit(main())
