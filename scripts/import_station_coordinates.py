import argparse
import json
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from neareast_data.station_coordinates import StationCoordinateIngestionService


def main() -> None:
    parser = argparse.ArgumentParser(description="Import Korail station coordinates from CSV")
    parser.add_argument("csvPath", type=Path)
    parser.add_argument(
        "--reference-date", dest="referenceDate", type=date.fromisoformat, required=True
    )
    parser.add_argument("--dry-run", dest="dryRun", action="store_true")
    parser.add_argument("--only-missing", dest="onlyMissing", action="store_true")
    arguments = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with Session(engine) as session:
            report = StationCoordinateIngestionService.importCsv(
                session,
                arguments.csvPath,
                arguments.referenceDate,
                arguments.dryRun,
                arguments.onlyMissing,
            )
        print(json.dumps(report, ensure_ascii=False))
    except (ValueError, OSError) as exception:
        raise SystemExit(str(exception)) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
