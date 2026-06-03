from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from webapp.app import app

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
