import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.seed import importSeed
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Restore the public seed without external API calls")
    parser.add_argument("--dry-run", action="store_true", dest="dryRun")
    parser.add_argument("--path", type=Path, default=Path(os.environ.get(
        "NEAREAST_SEED_OUTPUT", str(root / "neareast.seed.gz"))))
    arguments = parser.parse_args()
    load_dotenv(root / ".env")
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with engine.begin() as connection:
            report = importSeed(connection, arguments.path, arguments.dryRun)
        print(json.dumps(report))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
