import hashlib
from urllib.error import URLError
from urllib.request import urlopen

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity, currentTime
from sqlalchemy.orm import Session

from neareast_data.merge_policy import writeSourceDocument
from neareast_data.quality import finding
from neareast_data.tourism import cleanText

NOTICE_URL = "https://theme.archives.go.kr/next/gazette/viewGazetteDetail.do?gazetteEventId=0028030725&actionType=keyword"
IMAGE_URL = "https://theme.archives.go.kr/viewer/common/archWebViewerStream.do?filePath=R:/EBOOK//R/gazette-ebook-20061019/1969/eBook_Contents/ba0191276/ba0191276_4.jpg&pageInfo=1"
REVIEWED_IMAGE_HASH = "e4cd4442cbe6c0f8cc043a3cb0fe5aec215f358e34fb12a2955c479a518fd42f"
SEASONAL_URL = "https://info.korail.com/info/selectBbsNttView.do?bbsNo=199&key=911&nttNo=6418"


class HistoricalReferenceService:
    @staticmethod
    def validateSources(noticeImage: bytes, seasonalHtml: str) -> list[dict]:
        # The effective date was read from this exact gazette image; changed scans need review.
        if hashlib.sha256(noticeImage).hexdigest() != REVIEWED_IMAGE_HASH:
            raise ValueError(
                "Historical gazette image changed; review the original before importing"
            )
        seasonalText = "".join(cleanText(seasonalHtml).split())
        if not all(
            marker in seasonalText for marker in ("망상해수욕장역", "2016", "7월8일", "8월21일")
        ):
            raise ValueError(
                "Historical seasonal station announcement no longer matches reviewed evidence"
            )
        return [
            {
                "placeId": "heritage_pyeongneung",
                "title": "평능신호소 사용 중지 기록",
                "sourceUrl": NOTICE_URL,
                "sourceDate": "1969-06-19",
                "effectiveDate": "1969-06-23",
                "sourceImageUrl": IMAGE_URL,
                "sourceSha256": REVIEWED_IMAGE_HASH,
                "body": "평능역으로 알려진 평능신호소는 영동선 북평~묵호 사이에 있던 신호소입니다. "
                "철도청 고시 제123호는 평능신호소를 1969년 6월 23일부터 사용 중지한다고 명시합니다. "
                "고시일은 1969년 6월 17일이며, 관보 제5277호의 발행일은 1969년 6월 19일입니다. "
                "관보 4쪽의 원문 이미지를 확인한 내용입니다.\n\n"
                "이 기록으로 정확한 현장 좌표, 현재 유구의 잔존 여부, 일반인 출입 가능 여부는 "
                "확인할 수 없습니다. 현재 여객열차를 탈 수 있는 역이나 방문 가능한 관광시설로 "
                "안내하지 않습니다.",
            },
            {
                "placeId": "station_mangsang_beach",
                "title": "망상해수욕장역 과거 계절 운영 기록",
                "sourceUrl": SEASONAL_URL,
                "sourceDate": "2016-07-12",
                "body": "코레일은 2016년 보도자료에서 망상해수욕장역을 그해 7월 8일부터 8월 21일까지 "
                "계절적으로 운영한다고 안내했습니다. 이 자료는 과거의 계절 운영 근거입니다.\n\n"
                "현재도 매년 운영한다는 의미가 아닙니다. 여행 날짜의 여객열차 정차 여부, "
                "현재 운영·폐지 여부와 정확한 좌표는 별도 확인이 필요합니다. "
                "이 역은 망상역과 별개의 장소입니다.",
            },
        ]

    @classmethod
    def collect(cls) -> list[dict]:
        try:
            with urlopen(IMAGE_URL, timeout=25) as response:
                noticeImage = response.read()
            with urlopen(SEASONAL_URL, timeout=25) as response:
                seasonalHtml = response.read().decode("utf-8")
        except (URLError, TimeoutError, UnicodeError):
            raise ValueError("Historical railway sources could not be retrieved") from None
        return cls.validateSources(noticeImage, seasonalHtml)

    @staticmethod
    def importRecords(
        session: Session, records: list[dict], dryRun: bool = False, commitChanges: bool = True
    ) -> dict:
        report = {"matchedIds": [], "changedDocuments": 0, "dryRun": dryRun}
        for record in records:
            place = session.get(PlaceEntity, record["placeId"])
            document = session.get(KnowledgeDocumentEntity, record["placeId"])
            if place is None or document is None:
                raise ValueError("Historical station and its original document must exist")
            body = record["body"] + f"\n\n출처: {record['sourceUrl']}"
            current = session.get(KnowledgeDocumentEntity, "historical:" + place.id) or document
            changed = current.body != body or current.title != record["title"]
            report["matchedIds"].append(place.id)
            report["changedDocuments"] += changed
            if dryRun:
                continue
            evidence = {key: value for key, value in record.items() if key not in ("body", "title")}
            evidence["checkedAt"] = currentTime().isoformat()
            metadata = dict(place.operatingInfo or {})
            reference = dict(metadata.get("railwayReference", {}))
            reference["historicalIdentity"] = finding(
                "present",
                "Official historical evidence; not current travel availability",
                [evidence],
            )
            if record.get("effectiveDate"):
                reference["fields"] = {
                    **reference.get("fields", {}),
                    "closureStatus": finding(
                        "present",
                        "Historical notice explicitly states cessation of use",
                        [evidence],
                    ),
                }
            place.operatingInfo = {**metadata, "railwayReference": reference}
            writeSourceDocument(session, "historical", place.id, record["title"], body,
                                document.kind, [place.id], document.keywords, record["sourceUrl"])
        if not dryRun and commitChanges:
            session.commit()
        return report
