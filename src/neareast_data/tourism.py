import math
import re
from html import unescape

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity, currentTime
from sqlalchemy.orm import Session

from neareast_data.merge_policy import (
    dateKey,
    mergeCoordinates,
    sourceDocumentId,
    writeSourceDocument,
)
from neareast_data.public_data import PublicDataApiError as TourismApiError
from neareast_data.public_data import PublicDataClient

BASE_URL = "https://apis.data.go.kr/B551011/KorService2"
SOURCE_URL = "https://www.data.go.kr/data/15101578/openapi.do"
LEGACY_PLACE_IDS = {
    "1223212": "poi_nongoldam",
    "126666": "poi_cheongok_cave",
    "129000": "poi_chotdaebawi",
    "2711035": "poi_dojjebigol",
    "125713": "poi_mangsang_beach",
    "132780": "poi_bukpyeong_market",
}
INTRO_FIELDS = {
    "usetime": "이용시간",
    "usetimeculture": "이용시간",
    "usetimeleports": "이용시간",
    "restdate": "쉬는 날",
    "restdateculture": "쉬는 날",
    "restdateleports": "쉬는 날",
    "restdateshopping": "쉬는 날",
    "opentime": "영업시간",
    "opendateshopping": "개장일",
    "infocenter": "문의",
    "infocenterculture": "문의",
    "infocenterleports": "문의",
    "infocentershopping": "문의",
    "parking": "주차",
    "parkingculture": "주차",
    "parkingleports": "주차",
    "parkingshopping": "주차",
    "usefee": "이용요금",
    "usefeeleports": "이용요금",
    "expguide": "체험 안내",
    "expagerange": "체험 연령",
    "useseason": "이용시기",
    "reservation": "예약 안내",
    "saleitem": "판매 품목",
    "spendtime": "관람 소요시간",
    "accomcount": "수용 인원",
    "chkpet": "반려동물 안내",
    "chkpetculture": "반려동물 안내",
    "chkpetleports": "반려동물 안내",
    "chkpetshopping": "반려동물 안내",
}


def cleanText(value) -> str:
    text = re.sub(
        r"<br\s*/?>|</p>", "\n", str(value if value is not None else ""), flags=re.IGNORECASE
    )
    text = re.sub(r"<[^>]+>", "", text)
    return "\n".join(line.strip() for line in unescape(text).splitlines() if line.strip())


class TourismClient(PublicDataClient):
    baseUrl = BASE_URL
    requestDefaults = {"MobileOS": "WEB", "MobileApp": "NearEast", "_type": "json"}

    def donghaeCodes(self) -> dict:
        provinces = self.listItems("ldongCode2")
        province = next((item for item in provinces if item["name"] == "강원특별자치도"), None)
        if province is None:
            raise TourismApiError("Gangwon administrative code is missing")
        cities = self.listItems("ldongCode2", lDongRegnCd=province["code"])
        city = next((item for item in cities if item["name"] == "동해시"), None)
        if city is None:
            raise TourismApiError("Donghae administrative code is missing")
        return {"lDongRegnCd": str(province["code"]), "lDongSignguCd": str(city["code"])}

    def collectDonghae(self, contentTypes: list[str]) -> list[dict]:
        region = self.donghaeCodes()
        candidates = {}
        for contentType in contentTypes:
            for item in self.listItems("areaBasedList2", contentTypeId=contentType, **region):
                candidates[str(item["contentid"])] = item
        for item in self.listItems("searchKeyword2", keyword="논골담길", **region):
            candidates[str(item["contentid"])] = item
        candidates.setdefault("132780", {"contentid": "132780"})
        records = []
        for contentId in sorted(candidates):
            details = self.listItems("detailCommon2", contentId=contentId)
            if len(details) != 1:
                raise TourismApiError(f"Missing or ambiguous detail for content {contentId}")
            detail = details[0]
            if any(str(detail.get(field, "")) != value for field, value in region.items()):
                raise TourismApiError(f"Content {contentId} is outside Donghae")
            introduction = self.listItems(
                "detailIntro2", contentId=contentId, contentTypeId=detail["contenttypeid"]
            )
            if len(introduction) > 1:
                raise TourismApiError(f"Ambiguous introduction for content {contentId}")
            repeated = self.listItems(
                "detailInfo2", contentId=contentId, contentTypeId=detail["contenttypeid"]
            )
            records.append(
                {
                    "common": detail,
                    "intro": introduction[0] if introduction else {},
                    "repeat": repeated,
                }
            )
        return records


class TourismIngestionService:
    @staticmethod
    def prepareRecord(record: dict) -> dict:
        common, intro = record["common"], record["intro"]
        repeated = sorted(
            record.get("repeat", []),
            key=lambda item: (str(item.get("serialnum", "")), str(item.get("infoname", ""))),
        )
        contentId = str(common["contentid"])
        title = cleanText(common.get("title"))
        overview = cleanText(common.get("overview"))
        if not title or not overview:
            raise ValueError(f"Title or overview is missing for content {contentId}")
        if not contentId.isdigit():
            raise ValueError("TourAPI content ID must be numeric")
        if "동해시" not in cleanText(common.get("addr1")):
            raise ValueError(f"Address is outside Donghae for content {contentId}")
        latitude, longitude = common.get("mapy"), common.get("mapx")
        coordinates = (None, None)
        coordinateStatus = "missing"
        if latitude and longitude:
            try:
                latitude, longitude = float(latitude), float(longitude)
            except (TypeError, ValueError):
                latitude, longitude = float("nan"), float("nan")
            # A correct address does not guarantee that the provider's coordinates are correct.
            if not (
                math.isfinite(latitude)
                and math.isfinite(longitude)
                and 37.3 <= latitude <= 37.7
                and 128.8 <= longitude <= 129.3
            ):
                coordinateStatus = "invalid"
            else:
                coordinates = latitude, longitude
                coordinateStatus = "withinDonghaeBounds"
        placeId = LEGACY_PLACE_IDS.get(contentId, f"poi_tourapi_{contentId}")
        if title.replace(" ", "") in ("논골담길", "논골담길(등대담화마을)"):
            placeId = "poi_nongoldam"
        address = " ".join(
            filter(None, (cleanText(common.get("addr1")), cleanText(common.get("addr2"))))
        )
        paragraphs = [overview, f"주소: {address}"]
        for field, label in INTRO_FIELDS.items():
            value = cleanText(intro.get(field))
            if value:
                paragraphs.append(f"{label}: {value}")
        for item in repeated:
            label, value = cleanText(item.get("infoname")), cleanText(item.get("infotext"))
            if label and value:
                paragraphs.append(f"{label}: {value}")
        modifiedAt = str(common.get("modifiedtime") or "")
        paragraphs.append(
            "운영시간과 휴무 정보는 제공기관의 안내이며 실시간 개장·통제 확인 결과는 아닙니다. "
            "안내되지 않은 항목은 미확인입니다."
        )
        paragraphs.append(f"출처: 한국관광공사 TourAPI / 콘텐츠 ID {contentId}\n{SOURCE_URL}")
        if modifiedAt:
            paragraphs.append(f"원천 수정일시: {modifiedAt}")
        return {
            "placeId": placeId,
            "title": title,
            "body": "\n\n".join(paragraphs),
            "lat": coordinates[0],
            "lng": coordinates[1],
            "metadata": {
                "provider": "한국관광공사 TourAPI",
                "contentId": contentId,
                "contentTypeId": str(common["contenttypeid"]),
                "address": address,
                "sourceUrl": SOURCE_URL,
                "sourceModifiedAt": modifiedAt or None,
                "homepage": cleanText(common.get("homepage")),
                "intro": {field: cleanText(value) for field, value in intro.items()},
                "repeat": [
                    {field: cleanText(value) for field, value in item.items()} for item in repeated
                ],
                "collection": {
                    "detailCommon2": "success",
                    "detailIntro2": "success",
                    "detailInfo2": "success" if "repeat" in record else "notCollected",
                },
                "rawCoordinates": {"lat": common.get("mapy"), "lng": common.get("mapx")},
                "liveStatus": "unknown",
                "coordinateStatus": coordinateStatus,
            },
        }

    @classmethod
    def importRecords(cls, session: Session, records: list[dict], dryRun: bool = False) -> dict:
        prepared = [cls.prepareRecord(record) for record in records]
        if len({record["placeId"] for record in prepared}) != len(prepared):
            raise ValueError("Multiple source records map to the same place")
        report = {
            "records": len(prepared),
            "newPlaces": 0,
            "skippedStale": 0,
            "changedDocuments": 0,
            "withCoordinates": 0,
            "dryRun": dryRun,
            "invalidCoordinateIds": [],
        }
        for record in prepared:
            place = session.get(PlaceEntity, record["placeId"])
            previous = (place.operatingInfo or {}).get("tourApi", {}) if place else {}
            if dateKey(previous.get("sourceModifiedAt")) > dateKey(record["metadata"]["sourceModifiedAt"]):
                report["skippedStale"] += 1
                continue
            document = session.get(KnowledgeDocumentEntity, sourceDocumentId("tourapi", record["metadata"]["contentId"]))
            if document is None:
                from sqlalchemy import select
                document = session.scalar(select(KnowledgeDocumentEntity).where(
                    KnowledgeDocumentEntity.sourceUrl == SOURCE_URL,
                    KnowledgeDocumentEntity.body == record["body"],
                ))
            report["newPlaces"] += place is None
            report["withCoordinates"] += record["lat"] is not None
            if record["metadata"]["coordinateStatus"] == "invalid":
                report["invalidCoordinateIds"].append(record["metadata"]["contentId"])
            changed = (
                document is None
                or document.body != record["body"]
                or document.title != record["title"]
            )
            report["changedDocuments"] += changed
            if dryRun:
                continue
            if place is None:
                place = PlaceEntity(
                    id=record["placeId"], name=record["title"], kind="poi", aliases=[]
                )
                session.add(place)
            if place.kind != "poi":
                raise ValueError(f"Tourism import cannot replace {place.kind}: {place.id}")
            place.aliases = list(
                dict.fromkeys(
                    [*place.aliases, *([record["title"]] if record["title"] != place.name else [])]
                )
            )
            mergeCoordinates(place, record["lat"], record["lng"], SOURCE_URL,
                             record["metadata"]["sourceModifiedAt"], priority=70)
            place.sourceUrl = SOURCE_URL
            place.operatingInfo = {
                **(place.operatingInfo or {}),
                "tourApi": {**record["metadata"], "fetchedAt": currentTime().isoformat()},
            }
            writeSourceDocument(
                session, "tourapi", record["metadata"]["contentId"], record["title"],
                record["body"], "poi", [place.id], [place.name, *place.aliases], SOURCE_URL,
            )
        if not dryRun:
            session.commit()
        return report
