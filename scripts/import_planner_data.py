import argparse
import json
from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from neareast_data.catalog import syncPlannerCatalog
from neareast_data.planner_dataset import PlannerDatasetIngestionService


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import and verify a complete rail-planner dataset"
    )
    parser.add_argument("directory", type=Path)
    parser.add_argument("--dry-run", dest="dryRun", action="store_true")
    arguments = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with Session(engine) as session, session.begin():
            report = PlannerDatasetIngestionService.importDirectory(
                session, arguments.directory, arguments.dryRun
            )
            if not arguments.dryRun:
                report["catalog"] = syncPlannerCatalog(session)
        print(json.dumps(report, ensure_ascii=False))
    except (ValueError, OSError, KeyError) as exception:
        raise SystemExit(f"Import rejected: {exception}") from None
    except SQLAlchemyError as exception:
        raise SystemExit(f"Database import failed: {type(exception).__name__}") from None
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
