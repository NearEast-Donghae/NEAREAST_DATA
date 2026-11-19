import hashlib
import re

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity
from neareast_api.db.planner_entities import PlannerDatasetEntity, PlannerLocationEntity
from neareast_api.modules.places.identity import canonicalPlaceId  # noqa: F401
from sqlalchemy import select

from neareast_data.merge_policy import mergeCoordinates, writeSourceDocument
from neareast_data.planner_dataset import findCanonicalPlace


def syncPlannerCatalog(session):
    places = {place.id: place for place in session.scalars(select(PlaceEntity))}
    rows = list(session.scalars(select(PlannerLocationEntity).join(PlannerDatasetEntity).order_by(
        PlannerDatasetEntity.importedAt, PlannerLocationEntity.position,
    )))
    for row in rows:
        record = row.payload
        canonicalId = findCanonicalPlace(record, places)
        if canonicalId is None and row.canonicalPlaceId and not row.canonicalPlaceId.startswith("planner_"):
            canonicalId = row.canonicalPlaceId
        if canonicalId is None:
            def normalizedName(name):
                return re.sub(r"\([^)]*\)", "", name).replace(" ", "")

            names = {normalizedName(record["name"])}
            matches = [place.id for place in places.values()
                       if not place.id.startswith("planner_")
                       and (place.kind == "station") == (row.kind == "station")
                       and names.intersection(normalizedName(name)
                                              for name in [place.name, *place.aliases])]
            canonicalId = matches[0] if len(matches) == 1 else None
        canonicalId = canonicalId or row.canonicalPlaceId or "planner_" + hashlib.sha256(row.id.encode()).hexdigest()[:32]
        if canonicalId not in places:
            place = PlaceEntity(id=canonicalId, name=row.name[:120],
                                kind="station" if row.kind == "station" else "poi", aliases=[])
            session.add(place)
            places[canonicalId] = place
        place = places[canonicalId]
        if row.canonicalPlaceId and row.canonicalPlaceId != canonicalId:
            previous = places[row.canonicalPlaceId]
            previous.operatingInfo = {**(previous.operatingInfo or {}), "canonicalPlaceId": canonicalId}
            for document in session.scalars(select(KnowledgeDocumentEntity)):
                if previous.id in document.places:
                    document.places = list(dict.fromkeys(
                        canonicalId if identifier == previous.id else identifier
                        for identifier in document.places
                    ))
        place.aliases = list(dict.fromkeys([*(place.aliases or []), row.name]))
        sources = record.get("sources", [])
        priorities = {"verified_places": 100, "kr_stations": 90, "tourapi": 70}
        coordinateRefs = set(record.get("field_sources", {}).get("latitude", []))
        coordinateSources = [source for source in sources
                             if source.get("source_ref") in coordinateRefs]
        source = max(coordinateSources or sources or [{}],
                     key=lambda entry: priorities.get(entry.get("dataset"), 50))
        mergeCoordinates(place, row.latitude, row.longitude,
                         source.get("url") or "hayeons_data",
                         source.get("record_date") or source.get("snapshot_date"),
                         priorities.get(source.get("dataset"), 50))
        place.operatingInfo = {
            **(place.operatingInfo or {}),
            "planner": {"originalId": row.id, "datasetId": row.datasetId,
                        "visitAllowed": row.visitAllowed, "routingReady": row.routingReady,
                        "defaultStayMinutes": record.get("default_stay_minutes"),
                        "observedStayMinutes": record.get("observed_stay_minutes"),
                        "sources": sources},
        }
        session.flush()
        row.canonicalPlaceId = canonicalId
        description = record.get("description")
        if description:
            urls = list(dict.fromkeys(source["url"] for source in sources if source.get("url")))
            writeSourceDocument(session, "planner", row.id, row.name, description,
                                "station" if row.kind == "station" else "poi", [canonicalId],
                                [row.name], "\n".join(urls) or None)
    session.flush()
    return {"locations": len(rows), "canonicalPlaces": len(places),
            "unmapped": sum(row.canonicalPlaceId is None for row in rows)}
