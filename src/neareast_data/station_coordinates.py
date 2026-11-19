import csv
import hashlib
import io
import math
from datetime import date
from pathlib import Path

from neareast_api.db.entities import PlaceEntity, currentTime
from sqlalchemy.orm import Session

from neareast_data.merge_policy import mergeCoordinates

SOURCE_URL = "https://www.data.go.kr/data/15127532/fileData.do"
KR_SOURCE_URL = "https://www.data.go.kr/data/15067652/fileData.do"
STATION_IDS = {
    "동해": "station_donghae",
    "묵호": "station_mukho",
    "추암": "station_chuam",
    "망상": "station_mangsang",
    "망상해수욕장": "station_mangsang_beach",
    "삼화": "station_samhwa",
    "묵호항": "station_mukhohang",
}
REQUIRED_COLUMNS = {"역명", "위도", "경도"}


class StationCoordinateIngestionService:
    @staticmethod
    def readCsv(path: Path) -> tuple[list[dict], str, str]:
        sourceBytes = path.read_bytes()
        try:
            text = sourceBytes.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = sourceBytes.decode("cp949")
        reader = csv.DictReader(io.StringIO(text))
        columns = set(reader.fieldnames or [])
        sourceUrl = SOURCE_URL
        if REQUIRED_COLUMNS.issubset(columns):
            rows = list(reader)
        elif {"역이름", "위도좌표", "경도좌표"}.issubset(columns):
            sourceUrl = KR_SOURCE_URL
            rows = [
                {
                    "역명": row["역이름"],
                    "위도": row["위도좌표"],
                    "경도": row["경도좌표"],
                    "지역본부": row.get("소속지사", ""),
                    "입력일": row.get("입력일", ""),
                    "주소": row.get("주소", ""),
                }
                for row in reader
            ]
        else:
            raise ValueError("CSV must contain Korail or Korea National Railway coordinate columns")
        return rows, hashlib.sha256(sourceBytes).hexdigest(), sourceUrl

    @classmethod
    def importCsv(
        cls,
        session: Session,
        path: Path,
        referenceDate: date,
        dryRun: bool = False,
        onlyMissing: bool = False,
    ) -> dict:
        rows, sourceHash, sourceUrl = cls.readCsv(path)
        matched = {}
        for row in rows:
            stationName = (row.get("역명") or "").strip().removesuffix("역")
            placeId = STATION_IDS.get(stationName)
            if placeId is None:
                continue
            if placeId in matched:
                raise ValueError(f"Duplicate station in CSV: {stationName}")
            try:
                latitude, longitude = float(row["위도"]), float(row["경도"])
            except (TypeError, ValueError):
                raise ValueError(f"Invalid coordinates for {stationName}") from None
            if not (
                math.isfinite(latitude)
                and math.isfinite(longitude)
                and 37.3 <= latitude <= 37.7
                and 128.8 <= longitude <= 129.3
            ):
                raise ValueError(f"Coordinates outside Donghae bounds: {stationName}")
            place = session.get(PlaceEntity, placeId)
            if place is None or place.kind != "station":
                raise ValueError(f"Station is missing from DB: {placeId}; run migrations first")
            matched[placeId] = (place, latitude, longitude, row)

        if not matched:
            raise ValueError("CSV contains no matching Donghae stations")
        skippedIds = [
            placeId
            for placeId, (place, _, _, _) in matched.items()
            if onlyMissing and place.lat is not None and place.lng is not None
        ]
        updates = {
            placeId: entry for placeId, entry in matched.items() if placeId not in skippedIds
        }
        report = {
            "sourceRows": len(rows),
            "matchedIds": list(matched),
            "skippedExistingIds": skippedIds,
            "missingFromFile": [
                placeId for placeId in STATION_IDS.values() if placeId not in matched
            ],
            "changedCoordinates": sum(
                place.lat != latitude or place.lng != longitude
                for place, latitude, longitude, _ in updates.values()
            ),
            "referenceDate": referenceDate.isoformat(),
            "dryRun": dryRun,
        }
        if dryRun:
            return report
        for place, latitude, longitude, row in updates.values():
            accepted = mergeCoordinates(place, latitude, longitude, sourceUrl,
                                        referenceDate.isoformat(), priority=90)
            if not accepted:
                continue
            place.sourceUrl = sourceUrl
            place.operatingInfo = {
                **(place.operatingInfo or {}),
                "stationCoordinates": {
                    "provider": "한국철도공사" if sourceUrl == SOURCE_URL else "국가철도공단",
                    "sourceUrl": sourceUrl,
                    "referenceDate": referenceDate.isoformat(),
                    "sourceFileName": path.name,
                    "sourceSha256": sourceHash,
                    "importedAt": currentTime().isoformat(),
                    "coordinateSystem": "WGS84",
                    "regionalOffice": (row.get("지역본부") or "").strip(),
                    "sourceRecordDate": (row.get("입력일") or "").strip() or None,
                    "address": (row.get("주소") or "").strip() or None,
                    "entranceCountText": (row.get("출입구 개수") or "").strip() or None,
                },
            }
        for placeId in [*STATION_IDS.values(), "heritage_pyeongneung"]:
            place = session.get(PlaceEntity, placeId)
            if place is None:
                continue
            metadata = place.operatingInfo or {}
            checks = dict(metadata.get("coordinateSourceChecks", {}))
            checks[sourceUrl] = {
                "status": "matched" if placeId in matched else "absentFromFile",
                "sourceUrl": sourceUrl,
                "sourceSha256": sourceHash,
                "referenceDate": referenceDate.isoformat(),
                "checkedAt": currentTime().isoformat(),
            }
            place.operatingInfo = {**metadata, "coordinateSourceChecks": checks}
        session.commit()
        return report
