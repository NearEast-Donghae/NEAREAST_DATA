import sys
from pathlib import Path

backend = Path(__file__).resolve().parents[2] / "NearEast_Backend"
sys.path.insert(0, str(backend / "tests"))
