import sys
from pathlib import Path
from streamlit.web import cli as stcli

app_path = (
    Path(sys._MEIPASS) / "sekisan.py"
    if getattr(sys, "frozen", False)
    else Path(__file__).parent / "sekisan.py"
)
sys.argv = [
    "streamlit", "run", str(app_path),
    "--global.developmentMode=false",
    "--server.headless=false",
    "--server.address=127.0.0.1",
    "--server.port=8501",
    "--browser.serverPort=8501",
]

stcli.main()