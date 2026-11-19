import hashlib
import math
import re

from neareast_api.db.entities import KnowledgeDocumentEntity, currentTime
from sqlalchemy import inspect, select

ENRICHED_PLACE_IDS = {
    "poi_chotdaebawi", "poi_nongoldam", "poi_mangsang_beach", "poi_dojjebigol",
}


def sourceDocumentId(provider: str, sourceId: str) -> str:
    identifier = f"{provider}:{sourceId}"
    if len(identifier) <= 100:
        return identifier
    return f"{provider}:{hashlib.sha256(sourceId.encode()).hexdigest()}"


def writeSourceDocument(session, provider, sourceId, title, body, kind, placeIds, keywords, sourceUrl):
    identifier = sourceDocumentId(provider, sourceId)
    document = session.get(KnowledgeDocumentEntity, identifier)
    if document is None:
        # Reuse an existing document only when both its source and content agree.
        document = session.scalar(select(KnowledgeDocumentEntity).where(
            KnowledgeDocumentEntity.sourceUrl == sourceUrl,
            KnowledgeDocumentEntity.body == body,
        ).order_by(KnowledgeDocumentEntity.id))
        if document is not None and set(document.places) != set(placeIds):
            document = None
    if document is None:
        document = KnowledgeDocumentEntity(id=identifier, keywords=[])
        session.add(document)
    values = {
        "title": title, "body": body, "kind": kind, "places": list(dict.fromkeys(placeIds)),
        "keywords": list(dict.fromkeys([*(document.keywords or []), *keywords])),
        "sourceUrl": sourceUrl,
    }
    if any(getattr(document, field) != value for field, value in values.items()):
        for field, value in values.items():
            setattr(document, field, value)
        document.updatedAt = currentTime()
    return document


def preserveKnowledge(session):
    """Run before the upstream data migrations: those replace four existing bodies."""
    if not inspect(session.connection()).has_table("knowledge_documents"):
        return 0
    documents = list(session.scalars(select(KnowledgeDocumentEntity)))
    preserved = 0
    for document in documents:
        if document.id not in ENRICHED_PLACE_IDS:
            continue
        identifier = sourceDocumentId("preserved", document.id)
        if session.get(KnowledgeDocumentEntity, identifier) is None:
            session.add(KnowledgeDocumentEntity(
                id=identifier, title=document.title, body=document.body, kind=document.kind,
                places=list(document.places), keywords=list(document.keywords),
                sourceUrl=document.sourceUrl, updatedAt=document.updatedAt,
            ))
            preserved += 1
    session.flush()
    return preserved


def validCoordinates(latitude, longitude):
    return (
        type(latitude) in (int, float) and type(longitude) in (int, float)
        and math.isfinite(latitude) and math.isfinite(longitude)
        and 37.3 <= latitude <= 37.7 and 128.8 <= longitude <= 129.3
    )


def dateKey(value):
    return re.sub(r"\D", "", str(value or ""))[:14].ljust(14, "0")


def mergeCoordinates(place, latitude, longitude, source, referenceDate=None, priority=50):
    metadata = dict(place.operatingInfo or {})
    selection = metadata.get("coordinateSelection")
    if selection is None and validCoordinates(place.lat, place.lng):
        legacy = metadata.get("stationCoordinates") or metadata.get("tourApi") or {}
        selection = {
            "source": legacy.get("sourceUrl") or place.sourceUrl or "existing",
            "priority": 90 if "stationCoordinates" in metadata else 70,
            "referenceDate": legacy.get("referenceDate") or legacy.get("sourceModifiedAt"),
        }
    accepted = validCoordinates(latitude, longitude) and (
        not validCoordinates(place.lat, place.lng)
        or selection is None
        or (priority, dateKey(referenceDate)) >= (
            selection.get("priority", 0), dateKey(selection.get("referenceDate"))
        )
    )
    evidence = dict(metadata.get("coordinateEvidence", {}))
    evidence[source] = {
        "latitude": latitude, "longitude": longitude, "referenceDate": referenceDate,
        "priority": priority, "status": "accepted" if accepted else "retainedExisting",
    }
    if accepted:
        place.lat, place.lng = latitude, longitude
        selection = {"source": source, "priority": priority, "referenceDate": referenceDate}
    place.operatingInfo = {
        **metadata, "coordinateSelection": selection, "coordinateEvidence": evidence,
    }
    return accepted
