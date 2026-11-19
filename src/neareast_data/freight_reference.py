import re
from html.parser import HTMLParser
from urllib.error import URLError
from urllib.request import urlopen

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity, currentTime
from sqlalchemy.orm import Session

from neareast_data.quality import finding
from neareast_data.station_coordinates import STATION_IDS

SOURCE_URL = "https://info.korail.com/info/contents.do?key=870"
FREIGHT_CATEGORIES = {"시멘트", "컨테이너", "석탄", "철강", "유류", "광석"}


class FreightTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = []
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        if tag in ("td", "th"):
            self.cell = []

    def handle_data(self, text):
        if self.cell is not None:
            self.cell.append(text)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        if tag == "tr" and self.row:
            self.rows.append(self.row)
            self.row = []


class FreightReferenceService:
    @staticmethod
    def parsePage(html: str) -> dict:
        parser = FreightTableParser()
        parser.feed(html)
        categories = {
            row[0]: row[1] for row in parser.rows if len(row) == 2 and row[0] in FREIGHT_CATEGORIES
        }
        if set(categories) != FREIGHT_CATEGORIES:
            raise ValueError("Official freight table is incomplete or its format changed")
        matched = {}
        for category, names in categories.items():
            for name in names.split(","):
                placeId = STATION_IDS.get(name.strip().removesuffix("역"))
                if placeId:
                    matched.setdefault(placeId, []).append(category)
        if not matched:
            raise ValueError("Official freight table contains no recognized Donghae stations")
        return {
            "stations": matched,
            "sourceUrl": SOURCE_URL,
            "pageBasis": re.findall(r"\d{2,4}년\s*말\s*기준", html),
            "checkedAt": currentTime().isoformat(),
        }

    @classmethod
    def collect(cls) -> dict:
        try:
            with urlopen(SOURCE_URL, timeout=25) as response:
                html = response.read().decode("utf-8")
        except (URLError, TimeoutError, UnicodeError):
            raise ValueError("Official freight page could not be retrieved") from None
        return cls.parsePage(html)

    @staticmethod
    def importRecords(
        session: Session, source: dict, dryRun: bool = False, commitChanges: bool = True
    ) -> dict:
        report = {"matchedIds": list(source["stations"]), "changedDocuments": 0, "dryRun": dryRun}
        for placeId, categories in source["stations"].items():
            place = session.get(PlaceEntity, placeId)
            if place is None or place.kind != "station":
                raise ValueError(f"Freight source cannot replace an unknown station: {placeId}")
            documentId = f"official_freight_{placeId}"
            title = f"{place.name} 공식 화물취급 안내"
            body = (
                f"한국철도공사 공식 화물취급역 현황의 발송역 목록에 {place.name}이 기재되어 있습니다.\n"
                f"기재된 취급품목: {', '.join(sorted(categories))}.\n\n"
                "이는 화물취급 목록 등재 근거입니다. 여객열차 정차 여부, 실제 당일 화물 운행, "
                "일반인 출입 가능 여부를 확인한 자료는 아닙니다.\n\n"
                f"페이지의 전체 사업현황 기준 표기: {', '.join(source['pageBasis']) or '미표기'}. "
                "취급역별 변경일은 별도로 제공되지 않습니다.\n"
                f"출처: {SOURCE_URL}"
            )
            document = session.get(KnowledgeDocumentEntity, documentId)
            changed = document is None or document.body != body
            report["changedDocuments"] += changed
            if dryRun:
                continue
            metadata = dict(place.operatingInfo or {})
            reference = dict(metadata.get("railwayReference", {}))
            reference["fields"] = {
                **reference.get("fields", {}),
                "freightService": finding(
                    "present",
                    "Listed in the official dispatch-station table; not a live service confirmation",
                    [
                        {
                            "sourceUrl": SOURCE_URL,
                            "categories": categories,
                            "checkedAt": source["checkedAt"],
                            "pageBasis": source["pageBasis"],
                        }
                    ],
                ),
            }
            place.operatingInfo = {**metadata, "railwayReference": reference}
            if document is None:
                document = KnowledgeDocumentEntity(
                    id=documentId,
                    kind="station",
                    places=[placeId],
                    keywords=[place.name, "화물", *categories],
                    title=title,
                    body=body,
                    sourceUrl=SOURCE_URL,
                )
                session.add(document)
            elif changed:
                document.body, document.title = body, title
                document.updatedAt = currentTime()
        if not dryRun and commitChanges:
            session.commit()
        return report
