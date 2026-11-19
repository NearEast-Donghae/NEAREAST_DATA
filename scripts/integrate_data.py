import argparse
import csv
import hashlib
import json
from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.reference_entities import DataReferenceEntity
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from neareast_data.catalog import syncPlannerCatalog
from neareast_data.merge_policy import preserveKnowledge


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("preserve", "catalog", "references"))
    parser.add_argument("--directory", type=Path)
    arguments = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with Session(engine) as session, session.begin():
            if arguments.operation == "preserve":
                report = {"preserved": preserveKnowledge(session)}
            elif arguments.operation == "catalog":
                report = syncPlannerCatalog(session)
            else:
                if arguments.directory is None:
                    parser.error("references requires --directory")
                report = {}
                for path in sorted(arguments.directory.glob("*.csv")):
                    with path.open(encoding="utf-8-sig", newline="") as stream:
                        records = list(csv.DictReader(stream))
                    for record in records:
                        identifier = hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()
                        session.merge(DataReferenceEntity(
                            collection=path.stem, id=identifier, payload=record,
                        ))
                    report[path.stem] = len(records)
        print(json.dumps(report, ensure_ascii=False))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
