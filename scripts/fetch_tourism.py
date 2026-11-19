import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.entities import PlaceEntity
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from neareast_data.tourism import TourismApiError, TourismClient, TourismIngestionService


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect official Donghae tourism into PostgreSQL")
    parser.add_argument(
        "--dry-run", action="store_true", help="Call TourAPI without changing the DB"
    )
    parser.add_argument(
        "--types", nargs="+", choices=["12", "14", "28", "38"], default=["12", "14", "28"]
    )
    arguments = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    key = os.environ.get("NEAREAST_TOUR_API_KEY") or os.environ.get("NEAREAST_DATA_GO_KR_KEY", "")
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with engine.connect() as connection:
            connection.execute(select(PlaceEntity.id).limit(1))
        records = TourismClient(key).collectDonghae(arguments.types)
        with Session(engine) as session:
            report = TourismIngestionService.importRecords(session, records, arguments.dry_run)
        print(json.dumps(report))
    except (TourismApiError, ValueError) as exception:
        raise SystemExit(str(exception)) from None
    except SQLAlchemyError:
        raise SystemExit(
            "Database access failed; start PostgreSQL and apply migrations first"
        ) from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
