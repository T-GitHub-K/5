import sys
from pathlib import Path

from streamlit.web import cli as stcli

bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
app_file = bundle_dir / "app.py"

sys.argv = [
      "streamlit",
      "run",
      str(app_file),
      "--server.address=127.0.0.1",
      "--server.port=8501",
      "--browser.gatherUsageStats=false",
  ]

raise SystemExit(stcli.main())