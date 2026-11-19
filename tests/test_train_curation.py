import json
from copy import deepcopy
from pathlib import Path

import pytest
from neareast_api.db.entities import TimetableSnapshotEntity, TrainRunEntity, TrainStopEntity
from sqlalchemy import select
from sqlalchemy.orm import Session
from storage_support import createStorageApp

from neareast_data.service import IngestionService
from neareast_data.train_curation import applyTrainCuration, curateTrains

FACTS = json.loads((Path(__file__).resolve().parents[1] /
                   "sources/curation/train-types-20261121.json").read_text(encoding="utf-8"))


def testDateBoundNumberAndTypeCorrectionKeepsInputAndTimes():
    original = [{"no": "1814", "stops": [{"dep": "12:11", "arr": "12:10"}]}]
    previous = deepcopy(original)
    reviewed = curateTrains(original, "2026-11-21", FACTS)
    assert reviewed[0]["no"] == "1804"
    assert reviewed[0]["original_no"] == "1814"
    assert reviewed[0]["type"] == "ITX-마음"
    assert reviewed[0]["stops"] == original[0]["stops"]
    assert original == previous
    assert curateTrains(original, "2026-11-22", FACTS) == original
    assert curateTrains(reviewed, "2026-11-21", FACTS) == reviewed


def testNumberCollisionRejectsWholeBatch():
    with pytest.raises(ValueError, match="collides"):
        curateTrains([{"no": "1814"}, {"no": "1804"}], "2026-11-21", FACTS)


@pytest.mark.filterwarnings("error::sqlalchemy.exc.SAWarning")
def testStoredCurationSurvivesReimportAndKeepsStopKeys():
    app = createStorageApp()
    try:
        with Session(app.state.databaseEngine) as session:
            snapshot = session.get(TimetableSnapshotEntity, "2026-11-21")
            runs = list(session.scalars(select(TrainRunEntity).order_by(TrainRunEntity.id)))
            raw = {"meta": deepcopy(snapshot.metadataValue), "stations": snapshot.stations,
                   "trains": [{**run.details, "stops": [stop.details for stop in session.scalars(
                       select(TrainStopEntity).where(TrainStopEntity.serviceId == run.id)
                       .order_by(TrainStopEntity.position))]} for run in runs]}
            before = [(stop.id, stop.details) for stop in session.scalars(select(TrainStopEntity)
                                                                        .order_by(TrainStopEntity.id))]
            assert applyTrainCuration(session, FACTS)["typed"] == 63
            session.commit()
            assert session.get(TrainRunEntity, "2026-11-21:1814").trainNumber == "1804"
            IngestionService.importTimetable(session, raw)
            session.expire_all()
            corrected = session.get(TrainRunEntity, "2026-11-21:1814")
            assert corrected.trainNumber == "1804"
            assert corrected.trainTypeSource == FACTS["SOURCE"]
            after = [(stop.id, stop.details) for stop in session.scalars(select(TrainStopEntity)
                                                                       .order_by(TrainStopEntity.id))]
            assert after == before
    finally:
        app.state.databaseEngine.dispose()
