from copy import deepcopy

from neareast_api.core.train_types import TRAIN_TYPES
from neareast_api.db.entities import TimetableSnapshotEntity, TrainRunEntity
from neareast_api.db.reference_entities import DataReferenceEntity
from sqlalchemy import select

COLLECTION = "reviewed_train_types"


def curateTrains(trains, targetDate, facts):
    reviewed = deepcopy(trains)
    if facts["validDate"] != targetDate:
        return reviewed
    if set(facts["confirmedTypes"].values()) - set(TRAIN_TYPES):
        raise ValueError("Unsupported reviewed train type")
    for rule in facts["numberOverrides"]:
        if rule["validDate"] != targetDate:
            continue
        original = next((train for train in reviewed if train["no"] == rule["originalNumber"]), None)
        if original is None:
            continue
        if any(train["no"] == rule["displayNumber"] for train in reviewed):
            raise ValueError("Reviewed train number collides with an existing service")
        original["original_no"] = original["no"]
        original["no"] = rule["displayNumber"]
        original["number_correction"] = {
            **rule, "source": facts["SOURCE"], "evidenceUrl": facts["evidenceUrl"],
            "checkedAt": facts["checkedAt"],
        }
    for train in reviewed:
        if train["no"] in facts["confirmedTypes"]:
            train["type"] = facts["confirmedTypes"][train["no"]]
            train["type_source"] = facts["SOURCE"]
    return reviewed


def applyTrainCuration(session, facts):
    snapshot = session.get(TimetableSnapshotEntity, facts["validDate"])
    if snapshot is None:
        raise ValueError("The reviewed timetable date is not loaded")
    runs = list(session.scalars(select(TrainRunEntity).where(
        TrainRunEntity.snapshotId == snapshot.id).order_by(TrainRunEntity.id)))
    reviewed = curateTrains([run.details for run in runs], snapshot.id, facts)
    for run, details in zip(runs, reviewed, strict=True):
        # Keep the service primary key so existing stop records remain attached.
        run.trainNumber = details["no"]
        run.trainType = details.get("type", run.trainType)
        run.trainTypeSource = details.get("type_source", run.trainTypeSource)
        run.details = details
    metadataValue = deepcopy(snapshot.metadataValue)
    limits = [limit for limit in metadataValue.get("limits", [])
              if "data/train_types.json" not in limit]
    metadataValue["limits"] = limits
    note = "차종과 1814→1804 번호 표시는 2026-11-20 팀원의 레일블루 수동 확인값입니다. 시각은 기존 추정값이며 당일 운행을 보장하지 않습니다."
    if note not in limits:
        limits.append(note)
    snapshot.metadataValue = metadataValue
    session.merge(DataReferenceEntity(collection=COLLECTION, id=snapshot.id, payload=facts))
    session.flush()
    return {"date": snapshot.id, "services": len(runs),
            "typed": sum(run.trainType is not None for run in runs),
            "timeChanges": 0, "source": facts["SOURCE"]}
