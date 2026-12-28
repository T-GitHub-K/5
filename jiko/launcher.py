import sys
import socket
from pathlib import Path
import ctypes

from streamlit.web import cli as stcli

bundle_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
app_file = bundle_dir / "app.py"

mutex = ctypes.windll.kernel32.CreateMutexW(None, True, "Local\\JikoDrawingTool")
if ctypes.windll.kernel32.GetLastError() == 183:
    raise SystemExit(0)

with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]

sys.argv = [
      "streamlit",
      "run",
      str(app_file),
      "--server.address=127.0.0.1",
      f"--server.port={port}",
      "--browser.gatherUsageStats=false",
  ]

raise SystemExit(stcli.main())