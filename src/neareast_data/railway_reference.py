from neareast_api.db.entities import PlaceEntity, currentTime
from sqlalchemy.orm import Session

from neareast_data.public_data import PublicDataClient
from neareast_data.quality import finding
from neareast_data.station_coordinates import STATION_IDS

SOURCE_URL = "https://www.data.go.kr/data/15098552/openapi.do"


class RailwayReferenceClient(PublicDataClient):
    baseUrl = "https://apis.data.go.kr/1613000/TrainInfo"
    requestDefaults = {"_type": "json"}

    def collectStations(self) -> list[dict]:
        return self.listItems("GetCtyAcctoTrainSttnList", cityCode="32")


class RailwayReferenceService:
    @staticmethod
    def importRecords(
        session: Session, records: list[dict], dryRun: bool = False, commitChanges: bool = True
    ) -> dict:
        if not records:
            raise ValueError("Empty provincial station list cannot establish coverage")
        indexed = {}
        for item in records:
            name = str(item.get("nodename", "")).strip().removesuffix("역")
            if not name or not item.get("nodeid") or name in indexed:
                raise ValueError("Missing or ambiguous station identity in TAGO response")
            indexed[name] = str(item["nodeid"])
        expected = {**STATION_IDS, "평능": "heritage_pyeongneung"}
        report = {
            "sourceRows": len(records),
            "matchedIds": [],
            "absentIds": [],
            "dryRun": dryRun,
            "historicalCompletenessVerified": False,
        }
        for name, placeId in expected.items():
            nodeId = indexed.get(name)
            report["matchedIds" if nodeId else "absentIds"].append(placeId)
            place = session.get(PlaceEntity, placeId)
            if dryRun or place is None:
                continue
            reference = dict((place.operatingInfo or {}).get("railwayReference", {}))
            reference["identity"] = finding(
                "present" if nodeId else "sourceMissing",
                "Listed station code does not establish current passenger service"
                if nodeId
                else "Absent from TAGO code list; this does not establish closure or nonexistence",
                [
                    {
                        "sourceUrl": SOURCE_URL,
                        "operation": "GetCtyAcctoTrainSttnList",
                        "cityCode": "32",
                        "nodeId": nodeId,
                        "checkedAt": currentTime().isoformat(),
                    }
                ],
            )
            place.operatingInfo = {**(place.operatingInfo or {}), "railwayReference": reference}
        if not dryRun and commitChanges:
            session.commit()
        return report
