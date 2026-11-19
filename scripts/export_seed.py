import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.seed import exportSeed
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from neareast_data.service import IngestionService
from neareast_data.train_curation import applyTrainCuration


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Build one portable public seed from the reviewed database")
    parser.add_argument("--output", type=Path, default=Path(os.environ.get(
        "NEAREAST_SEED_OUTPUT", str(root / "neareast.seed.gz"))))
    arguments = parser.parse_args()
    load_dotenv(root / ".env")
    settings = Settings.from_env()
    facts = json.loads((root / "sources/curation/train-types-20261121.json").read_text(encoding="utf-8"))
    engine = create_engine(build_database_url(settings))
    temporaryPath = arguments.output.with_suffix(".tmp")
    try:
        with Session(engine) as session:
            curation = applyTrainCuration(session, facts)
            pending = IngestionService.embedDocuments(session, settings.embedding_model)
            if pending["pending"]:
                raise ValueError("Changed documents need embedding before release: run scripts/ingest.py")
            session.commit()
        release = {
            "requiredRevision": "0006_train_type_contract",
            "createdAt": datetime.now(timezone.utc).isoformat(),
            "embeddingModel": settings.embedding_model, "embeddingDimensions": 1536,
            "snapshotIsLive": False, "trainCuration": curation,
            "snapshotTables": ["timetable_snapshots", "train_services", "train_stops", "planner_train_segments"],
        }
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        with engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection:
            report = exportSeed(connection, temporaryPath, releaseMetadata=release)
        temporaryPath.replace(arguments.output)
        print(json.dumps({**report, "release": release, "file": arguments.output.name}, ensure_ascii=False))
    finally:
        engine.dispose()
        temporaryPath.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
