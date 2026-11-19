from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.reference_entities import DataReferenceEntity
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session


def referenceRecords(collection):
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with Session(engine) as session:
            return list(session.scalars(select(DataReferenceEntity.payload).where(
                DataReferenceEntity.collection == collection,
            ).order_by(DataReferenceEntity.id)))
    finally:
        engine.dispose()
