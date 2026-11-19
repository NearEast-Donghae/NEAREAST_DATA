import math
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity
from sqlalchemy import select
from sqlalchemy.orm import Session

from neareast_data.station_coordinates import STATION_IDS
from neareast_data.tourism import cleanText

FIELD_RULES = {
    "hours": (
        ("usetime", "usetimeculture", "usetimeleports", "opentime"),
        ("이용시간", "운영시간", "관람시간", "개방시간"),
    ),
    "closure": (
        ("restdate", "restdateculture", "restdateleports", "restdateshopping"),
        ("휴무일", "쉬는날", "휴관일"),
    ),
    "fees": (("usefee", "usefeeleports"), ("입장료", "이용요금", "시설이용료", "관람료")),
    "contact": (
        ("infocenter", "infocenterculture", "infocenterleports", "infocentershopping"),
        ("문의", "문의처"),
    ),
    "parking": (
        ("parking", "parkingculture", "parkingleports", "parkingshopping"),
        ("주차시설", "주차장", "주차"),
    ),
    "reservation": (("reservation",), ("예약", "예약안내", "내국인예약안내", "외국인예약안내")),
    "pets": (
        ("chkpet", "chkpetculture", "chkpetleports", "chkpetshopping"),
        ("애완동물", "반려동물", "반려동물동반"),
    ),
}
UNKNOWN_VALUES = {"", "정보없음", "미상", "미확인", "확인중", "문의", "-", "N/A"}


def hasInformation(value) -> bool:
    return cleanText(value).replace(" ", "") not in UNKNOWN_VALUES


def finding(status: str, reason: str, evidence: list | None = None) -> dict:
    return {"status": status, "reason": reason, "evidence": evidence or []}


def freshness(source: dict, maximumAgeDays: int) -> dict:
    timestamp = source.get("sourceModifiedAt") or source.get("sourceRecordDate")
    timestamp = timestamp or source.get("referenceDate")
    try:
        if timestamp and len(timestamp) == 14 and timestamp.isdigit():
            observedAt = datetime.strptime(timestamp, "%Y%m%d%H%M%S").replace(
                tzinfo=ZoneInfo("Asia/Seoul")
            )
        else:
            observedAt = datetime.fromisoformat(timestamp)
            if observedAt.tzinfo is None:
                observedAt = observedAt.replace(tzinfo=ZoneInfo("Asia/Seoul"))
        ageDays = (datetime.now(timezone.utc) - observedAt).days
    except (TypeError, ValueError):
        return {"status": "unknown", "sourceDate": timestamp, "thresholdDays": maximumAgeDays}
    return {
        "status": "futureDate"
        if ageDays < 0
        else "stale"
        if ageDays > maximumAgeDays
        else "recent",
        "sourceDate": timestamp,
        "ageDays": ageDays,
        "thresholdDays": maximumAgeDays,
    }


class DataQualityService:
    @staticmethod
    def tourismField(source: dict, fieldName: str) -> dict:
        introKeys, repeatLabels = FIELD_RULES[fieldName]
        evidence = [
            {"operation": "detailIntro2", "field": key, "value": source["intro"][key]}
            for key in introKeys
            if hasInformation(source.get("intro", {}).get(key))
        ]
        evidence.extend(
            {"operation": "detailInfo2", "field": item["infoname"], "value": item["infotext"]}
            for item in source.get("repeat", [])
            if cleanText(item.get("infoname")).replace(" ", "") in repeatLabels
            and hasInformation(item.get("infotext"))
        )
        if evidence:
            return finding(
                "present", "Source provides a value; current accuracy is not verified", evidence
            )
        collection = source.get("collection", {})
        states = [
            collection.get(operation, "notCollected")
            for operation in ("detailIntro2", "detailInfo2")
        ]
        if "failed" in states:
            return finding("failed", "A required source request failed; absence is not established")
        if any(state != "success" for state in states):
            return finding("notCollected", "Required detail operations have not all completed")
        return finding(
            "sourceMissing",
            "No usable value in collected structured fields; not proof of absence elsewhere",
        )

    @staticmethod
    def coordinates(place: PlaceEntity, source: dict) -> dict:
        if place.lat is None or place.lng is None:
            if source.get("coordinateStatus") == "invalid":
                return finding(
                    "invalid",
                    "Provider coordinates failed validation",
                    [source.get("rawCoordinates", {})],
                )
            if source.get("collection", {}).get("detailCommon2") == "success":
                return finding("sourceMissing", "Provider did not supply both coordinates")
            checks = list((place.operatingInfo or {}).get("coordinateSourceChecks", {}).values())
            if checks and all(check["status"] == "absentFromFile" for check in checks):
                return finding(
                    "sourceMissing",
                    "Station is absent from checked coordinate files; other sources remain unchecked",
                    checks,
                )
            return finding(
                "notCollected", "No validated coordinates have been imported for this place"
            )
        if not (
            math.isfinite(place.lat)
            and math.isfinite(place.lng)
            and 37.3 <= place.lat <= 37.7
            and 128.8 <= place.lng <= 129.3
        ):
            return finding("invalid", "Coordinates fall outside the validation bounds")
        return finding(
            "present",
            "Regional bounds checked; exact entrance position is not verified",
            [{"lat": place.lat, "lng": place.lng, "sourceUrl": source.get("sourceUrl")}],
        )

    @classmethod
    def auditPlace(
        cls, place: PlaceEntity, document: KnowledgeDocumentEntity | None, maximumAgeDays: int = 180
    ) -> dict:
        metadata = place.operatingInfo or {}
        tourism = metadata.get("tourApi", {})
        source = tourism or metadata.get("stationCoordinates", {})
        fields = {"coordinates": cls.coordinates(place, source)}
        fields["description"] = finding(
            "present" if document and document.body else "notCollected",
            "Stored description is not an independent factual verification",
            [{"sourceUrl": document.sourceUrl}] if document else [],
        )
        if place.kind == "poi":
            fields.update({name: cls.tourismField(tourism, name) for name in FIELD_RULES})
            fields["address"] = finding(
                "present" if hasInformation(tourism.get("address")) else "notCollected",
                "Address from the tourism provider",
                [{"value": tourism.get("address")}],
            )
            fields["accessibility"] = finding(
                "notCollected", "Barrier-free detail source has not been collected"
            )
            fields["liveOpening"] = finding(
                "notCollected", "Published hours do not establish live opening status"
            )
        else:
            reference = metadata.get("railwayReference", {})
            for name in ("passengerService", "freightService", "closureStatus"):
                fields[name] = reference.get("fields", {}).get(
                    name,
                    finding(
                        "notCollected",
                        "Requires dated operational evidence; no-result queries are insufficient",
                    ),
                )
            fields["railwayIdentity"] = reference.get(
                "identity",
                finding(
                    "notCollected", "Existing service catalog entry awaits source reconciliation"
                ),
            )
            if fields["railwayIdentity"]["status"] != "present":
                positiveEvidence = reference.get("historicalIdentity")
                if positiveEvidence is None and fields["freightService"]["status"] == "present":
                    positiveEvidence = finding(
                        "present",
                        "Station identified in official freight source",
                        fields["freightService"]["evidence"],
                    )
                if positiveEvidence is not None:
                    fields["railwayIdentity"] = positiveEvidence
            fields["liveOpening"] = finding(
                "notApplicable", "Use dated rail service information for railway entries"
            )
        return {
            "placeId": place.id,
            "name": place.name,
            "kind": place.kind,
            "sourceUrl": source.get("sourceUrl"),
            "retrievedAt": source.get("fetchedAt") or source.get("importedAt"),
            "freshness": freshness(source, maximumAgeDays),
            "fields": fields,
        }

    @classmethod
    def audit(cls, session: Session, maximumAgeDays: int = 180) -> dict:
        documents = {}
        for document in session.scalars(select(KnowledgeDocumentEntity)):
            if document.id.startswith("seed-preserved:") and not document.sourceUrl:
                continue
            for placeId in document.places:
                existing = documents.get(placeId)
                if existing is None or (document.sourceUrl and not existing.sourceUrl):
                    documents[placeId] = document
        places = [place for place in session.scalars(select(PlaceEntity).order_by(PlaceEntity.id))
                  if not (place.operatingInfo or {}).get("canonicalPlaceId")]
        reports = [
            cls.auditPlace(place, documents.get(place.id), maximumAgeDays) for place in places
        ]
        counts = {}
        for report in reports:
            for name, result in report["fields"].items():
                counts.setdefault(name, Counter())[result["status"]] += 1
        expected = {*STATION_IDS.values(), "heritage_pyeongneung"}
        return {
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "places": len(places),
            "railwayScope": {
                "status": "provisional",
                "historicalCompletenessVerified": False,
                "expectedCatalogIds": sorted(expected),
                "missingCatalogIds": sorted(expected - {place.id for place in places}),
                "note": "Seven service-catalog stations and one historical candidate; not an exhaustive historical registry",
            },
            "fieldCounts": counts,
            "unresolvedCoordinates": [
                {"placeId": item["placeId"], "name": item["name"], **item["fields"]["coordinates"]}
                for item in reports
                if item["fields"]["coordinates"]["status"] != "present"
            ],
            "items": reports,
        }
