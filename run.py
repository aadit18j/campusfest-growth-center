"""Start the CampusFest Growth Center: python run.py  (then open http://127.0.0.1:8000)."""
import os
import sys
import threading
import webbrowser

import uvicorn

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)

if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    if host == "127.0.0.1" and not os.getenv("NO_BROWSER") and "--no-browser" not in sys.argv:
        threading.Timer(2.5, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    uvicorn.run("backend.main:app", host=host, port=port)
