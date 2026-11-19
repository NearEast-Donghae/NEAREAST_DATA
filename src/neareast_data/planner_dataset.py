import csv
import hashlib
import json
import math
from datetime import date, datetime
from pathlib import Path

from neareast_api.db.entities import PlaceEntity
from neareast_api.db.planner_entities import (
    PlannerDatasetEntity,
    PlannerHubEntity,
    PlannerLineEntity,
    PlannerLineStationEntity,
    PlannerLocationEntity,
    PlannerStationEntity,
    PlannerTrainSegmentEntity,
)
from sqlalchemy import select
from sqlalchemy.orm import Session

from neareast_data.tourism import LEGACY_PLACE_IDS

DATASET_MODELS = {
    "locations.json": PlannerLocationEntity,
    "stations.json": PlannerStationEntity,
    "transport_hubs.json": PlannerHubEntity,
    "railway_lines.json": PlannerLineEntity,
    "trains.json": PlannerTrainSegmentEntity,
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def rejectConstant(value: str):
    raise ValueError(f"Non-finite JSON constant: {value}")


def readDataset(directory: Path) -> tuple[dict, dict]:
    records, manifest = {}, {}
    for filename in (*DATASET_MODELS, "locations.csv"):
        content = (directory / filename).read_bytes()
        manifest[filename] = {"sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content)}
        if filename.endswith(".json"):
            payload = json.loads(content.decode("utf-8-sig"), parse_constant=rejectConstant)
            require(isinstance(payload, list), f"{filename}: expected a list")
            require(all(isinstance(item, dict) for item in payload), f"{filename}: invalid record")
            identifiers = [item.get("id") for item in payload]
            require(
                all(
                    isinstance(identifier, str) and 0 < len(identifier) <= 64
                    for identifier in identifiers
                ),
                f"{filename}: invalid ID",
            )
            require(len(set(identifiers)) == len(identifiers), f"{filename}: duplicate ID")
            records[filename] = payload
    validateCsv(directory / "locations.csv", records["locations.json"])
    validateDataset(records)
    return records, manifest


def validateCsv(path: Path, locations: list[dict]) -> None:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        fieldNames = reader.fieldnames
    require(len(rows) == len(locations), "locations.csv: row count differs from JSON")
    for row, location in zip(rows, locations, strict=True):
        require(set(fieldNames or []) == set(location), "locations.csv: field names differ")
        for field, value in location.items():
            expected = "" if value is None else value
            if isinstance(value, (dict, list, bool)):
                try:
                    actual = json.loads(row[field])
                except (ValueError, TypeError):
                    raise ValueError(f"locations.csv: invalid {field}") from None
                require(actual == value, f"locations.csv: {location['id']} {field} differs")
            else:
                require(
                    row[field] == str(expected), f"locations.csv: {location['id']} {field} differs"
                )


def validateDataset(records: dict) -> None:
    locations = {item["id"]: item for item in records["locations.json"]}
    require(bool(locations), "Empty location snapshot")
    for location in locations.values():
        identifier = location["id"]
        require(
            isinstance(location.get("name"), str) and 0 < len(location["name"]) <= 200,
            f"{identifier}: invalid name",
        )
        require(
            location.get("kind") in {"station", "tourism", "transport_hub"},
            f"{identifier}: unknown kind",
        )
        require(location.get("crs") == "EPSG:4326", f"{identifier}: unsupported CRS")
        latitude, longitude = location.get("latitude"), location.get("longitude")
        complete = latitude is not None and longitude is not None
        absent = latitude is None and longitude is None
        require(complete or absent, f"{identifier}: incomplete coordinate pair")
        if complete:
            require(
                all(
                    type(value) in (int, float) and math.isfinite(value)
                    for value in (latitude, longitude)
                ),
                f"{identifier}: non-finite coordinates",
            )
            require(
                37.3 <= latitude <= 37.7 and 128.8 <= longitude <= 129.3,
                f"{identifier}: coordinates outside Donghae",
            )
        require(
            type(location.get("coordinate_ready")) is bool
            and location["coordinate_ready"] == complete,
            f"{identifier}: inconsistent coordinate readiness",
        )
        require(type(location.get("routing_ready")) is bool, f"{identifier}: invalid routing flag")
        require(
            location.get("visit_allowed") is None or type(location["visit_allowed"]) is bool,
            f"{identifier}: invalid visit flag",
        )
        require(
            not location["routing_ready"] or (complete and location["visit_allowed"] is True),
            f"{identifier}: unsafe routing readiness",
        )
        sourceIds = {source.get("source_ref") for source in location.get("sources", [])}
        require(bool(sourceIds) and None not in sourceIds, f"{identifier}: missing provenance")
        require(
            all(
                set(references) <= sourceIds
                for references in location.get("field_sources", {}).values()
            ),
            f"{identifier}: unresolved field source",
        )
    for filename, kind in (("stations.json", "station"), ("transport_hubs.json", "transport_hub")):
        require(
            {item["id"] for item in records[filename]}
            == {identifier for identifier, item in locations.items() if item["kind"] == kind},
            f"{filename}: missing or unexpected subset IDs",
        )
        for item in records[filename]:
            for field, value in locations[item["id"]].items():
                if field != "field_sources":
                    require(
                        item.get(field) == value, f"{filename}: conflicting common field {field}"
                    )
    stations = {item["id"]: item for item in records["stations.json"]}
    for line in records["railway_lines.json"]:
        members = line["station_ids"]
        require(
            len(members) == len(set(members)) and set(members) <= set(stations),
            f"{line['id']}: invalid station references",
        )
        require(type(line["station_order_verified"]) is bool, f"{line['id']}: invalid order flag")
    for segment in records["trains.json"]:
        identifier = segment["id"]
        require(
            segment.get("route_scope") == "queried_segment",
            f"{identifier}: unsupported route scope",
        )
        require(isinstance(segment.get("train_number"), str), f"{identifier}: invalid train number")
        serviceDate = date.fromisoformat(segment["service_date"])
        departure = datetime.fromisoformat(segment["departure"]["departure_at"])
        arrival = datetime.fromisoformat(segment["arrival"]["arrival_at"])
        require(
            departure.utcoffset() is not None and arrival.utcoffset() is not None,
            f"{identifier}: timezone required",
        )
        require(
            arrival >= departure and departure.date() == serviceDate,
            f"{identifier}: invalid service times",
        )
        for endpoint in (segment["departure"], segment["arrival"]):
            locationId = endpoint.get("location_id")
            require(bool(endpoint.get("tago_station_id")), f"{identifier}: missing TAGO ID")
            if locationId is not None:
                require(locationId in stations, f"{identifier}: unknown station reference")
                require(
                    stations[locationId].get("tago_station_id") == endpoint["tago_station_id"],
                    f"{identifier}: TAGO/local station mismatch",
                )


def summarizeDataset(records: dict) -> dict:
    locations = records["locations.json"]
    stations = records["stations.json"]
    return {
        "counts": {filename: len(items) for filename, items in records.items()},
        "locationsWithCoordinates": sum(item["coordinate_ready"] for item in locations),
        "routingReady": sum(item["routing_ready"] for item in locations),
        "stationsWithCoordinates": sum(item["coordinate_ready"] for item in stations),
        "missingStationCoordinates": [
            item["name"] for item in stations if not item["coordinate_ready"]
        ],
        "serviceDates": sorted({item["service_date"] for item in records["trains.json"]}),
        "csvMatchesLocations": True,
    }


def findCanonicalPlace(location: dict, existingPlaces: dict) -> str | None:
    if location["kind"] == "station":
        matches = [
            place.id
            for place in existingPlaces.values()
            if place.kind == "station" and place.name == location["name"]
        ]
        return matches[0] if len(matches) == 1 else None
    candidates = set()
    for source in location.get("sources", []):
        if source.get("dataset") == "tourapi" and source.get("source_id"):
            contentId = str(source["source_id"])
            placeId = LEGACY_PLACE_IDS.get(contentId, f"poi_tourapi_{contentId}")
            if placeId in existingPlaces:
                candidates.add(placeId)
    return next(iter(candidates)) if len(candidates) == 1 else None


class PlannerDatasetRepository:
    @staticmethod
    def loadRecords(session: Session, datasetId: str, filename: str) -> list[dict]:
        model = DATASET_MODELS[filename]
        if session.get(PlannerDatasetEntity, datasetId) is None:
            raise ValueError("Unknown planner dataset")
        return list(
            session.scalars(
                select(model.payload).where(model.datasetId == datasetId).order_by(model.position)
            )
        )

    @staticmethod
    def verify(session: Session, datasetId: str, records: dict) -> None:
        for filename, expected in records.items():
            actual = PlannerDatasetRepository.loadRecords(session, datasetId, filename)
            require(actual == expected, f"SQL round-trip mismatch: {filename}")
        members = list(
            session.execute(
                select(
                    PlannerLineStationEntity.lineId,
                    PlannerLineStationEntity.position,
                    PlannerLineStationEntity.stationId,
                )
                .where(PlannerLineStationEntity.datasetId == datasetId)
                .order_by(PlannerLineStationEntity.lineId, PlannerLineStationEntity.position)
            )
        )
        expectedMembers = sorted(
            (line["id"], position, stationId)
            for line in records["railway_lines.json"]
            for position, stationId in enumerate(line["station_ids"])
        )
        require(
            [tuple(member) for member in members] == expectedMembers,
            "SQL line-station relationship mismatch",
        )
        for location in session.scalars(
            select(PlannerLocationEntity).where(PlannerLocationEntity.datasetId == datasetId)
        ):
            for attribute, field in (
                ("name", "name"),
                ("kind", "kind"),
                ("latitude", "latitude"),
                ("longitude", "longitude"),
                ("coordinateReady", "coordinate_ready"),
                ("routingReady", "routing_ready"),
                ("visitAllowed", "visit_allowed"),
            ):
                require(
                    getattr(location, attribute) == location.payload[field],
                    f"SQL location column mismatch: {location.id} {field}",
                )


class PlannerDatasetIngestionService:
    @staticmethod
    def importDirectory(session: Session, directory: Path, dryRun: bool = False) -> dict:
        records, manifest = readDataset(directory)
        datasetId = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        summary = summarizeDataset(records)
        existing = session.get(PlannerDatasetEntity, datasetId)
        if existing:
            PlannerDatasetRepository.verify(session, datasetId, records)
            return {"datasetId": datasetId, "status": "unchanged", **summary}
        if dryRun:
            return {"datasetId": datasetId, "status": "validated", **summary}
        session.add(
            PlannerDatasetEntity(
                id=datasetId, sourceName="hayeons_data", manifest=manifest, summary=summary
            )
        )
        session.flush()
        existingPlaces = {place.id: place for place in session.scalars(select(PlaceEntity))}
        linked = 0
        for filename, model in DATASET_MODELS.items():
            for position, record in enumerate(records[filename]):
                attributes = {
                    "datasetId": datasetId,
                    "id": record["id"],
                    "position": position,
                    "payload": record,
                }
                if filename == "locations.json":
                    canonicalId = findCanonicalPlace(record, existingPlaces)
                    linked += canonicalId is not None
                    attributes.update(
                        name=record["name"],
                        kind=record["kind"],
                        latitude=record["latitude"],
                        longitude=record["longitude"],
                        coordinateReady=record["coordinate_ready"],
                        routingReady=record["routing_ready"],
                        visitAllowed=record["visit_allowed"],
                        canonicalPlaceId=canonicalId,
                    )
                elif filename == "stations.json":
                    attributes.update(
                        tagoStationId=record.get("tago_station_id"),
                        passengerHandling=record.get("passenger_handling"),
                        freightHandling=record.get("freight_handling"),
                    )
                elif filename == "railway_lines.json":
                    attributes.update(
                        name=record["name"], stationOrderVerified=record["station_order_verified"]
                    )
                elif filename == "trains.json":
                    attributes.update(
                        trainNumber=record["train_number"],
                        serviceDate=date.fromisoformat(record["service_date"]),
                        departureLocationId=record["departure"].get("location_id"),
                        arrivalLocationId=record["arrival"].get("location_id"),
                        departureTagoId=record["departure"]["tago_station_id"],
                        arrivalTagoId=record["arrival"]["tago_station_id"],
                        departureAt=datetime.fromisoformat(record["departure"]["departure_at"]),
                        arrivalAt=datetime.fromisoformat(record["arrival"]["arrival_at"]),
                    )
                session.add(model(**attributes))
            session.flush()
        for line in records["railway_lines.json"]:
            for position, stationId in enumerate(line["station_ids"]):
                session.add(
                    PlannerLineStationEntity(
                        datasetId=datasetId,
                        lineId=line["id"],
                        position=position,
                        stationId=stationId,
                    )
                )
        session.flush()
        PlannerDatasetRepository.verify(session, datasetId, records)
        return {"datasetId": datasetId, "status": "imported", "canonicalLinks": linked, **summary}
