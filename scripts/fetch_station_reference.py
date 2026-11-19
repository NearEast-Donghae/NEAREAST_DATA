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

from neareast_data.freight_reference import FreightReferenceService
from neareast_data.historical_reference import HistoricalReferenceService
from neareast_data.railway_reference import RailwayReferenceClient, RailwayReferenceService
from neareast_data.tourism import TourismApiError


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Reconcile railway catalog against TAGO station IDs"
    )
    parser.add_argument("--dry-run", dest="dryRun", action="store_true")
    arguments = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    key = os.environ.get("NEAREAST_DATA_GO_KR_KEY", "")
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with engine.connect() as connection:
            connection.execute(select(PlaceEntity.id).limit(1))
        records = RailwayReferenceClient(key).collectStations()
        freight = FreightReferenceService.collect()
        historical = HistoricalReferenceService.collect()
        with Session(engine) as session:
            report = RailwayReferenceService.importRecords(
                session, records, arguments.dryRun, False
            )
            report["freight"] = FreightReferenceService.importRecords(
                session, freight, arguments.dryRun, False
            )
            report["historical"] = HistoricalReferenceService.importRecords(
                session, historical, arguments.dryRun, False
            )
            if not arguments.dryRun:
                session.commit()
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
