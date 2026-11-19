import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alembic.migration import MigrationContext
from alembic.operations import Operations
from neareast_api.db.entities import PlaceEntity
from neareast_api.db.metadata import metadata
from neareast_api.db.planner_entities import (
    PlannerDatasetEntity,
    PlannerLineStationEntity,
    PlannerLocationEntity,
)
from sqlalchemy import create_engine, event, func, inspect, select
from sqlalchemy.orm import Session

from neareast_data.planner_dataset import (
    PlannerDatasetIngestionService,
    PlannerDatasetRepository,
    readDataset,
)


def fixtureRecords():
    station = {
        "id": "place-test-station",
        "name": "동해역",
        "kind": "station",
        "latitude": 37.498237,
        "longitude": 129.12391,
        "crs": "EPSG:4326",
        "coordinate_ready": True,
        "routing_ready": True,
        "visit_allowed": True,
        "default_stay_minutes": 20,
        "description": "시험용 설명",
        "sources": [{"source_ref": "source-test", "dataset": "test"}],
        "field_sources": {"name": ["source-test"]},
        "future_field": {"preserve": True},
    }
    unknown = {
        **station,
        "id": "place-unknown",
        "name": "좌표 미확보 장소",
        "kind": "tourism",
        "latitude": None,
        "longitude": None,
        "coordinate_ready": False,
        "routing_ready": False,
        "visit_allowed": None,
    }
    return {
        "locations.json": [station, unknown],
        "stations.json": [
            {
                **station,
                "tago_station_id": "NAT601485",
                "passenger_handling": True,
                "freight_handling": None,
            }
        ],
        "transport_hubs.json": [],
        "railway_lines.json": [
            {
                "id": "line-test",
                "name": "시험 노선",
                "station_ids": [station["id"]],
                "station_order_verified": False,
            }
        ],
        "trains.json": [
            {
                "id": "train-test",
                "train_number": "00843",
                "service_date": "2026-11-19",
                "route_scope": "queried_segment",
                "full_route": None,
                "intermediate_stops_available": False,
                "departure": {
                    "location_id": None,
                    "tago_station_id": "NAT010000",
                    "departure_at": "2026-11-19T10:59:00+09:00",
                },
                "arrival": {
                    "location_id": station["id"],
                    "tago_station_id": "NAT601485",
                    "arrival_at": "2026-11-19T13:36:00+09:00",
                },
            }
        ],
    }


def writeFixture(directory, records):
    for filename, items in records.items():
        (directory / filename).write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    with (directory / "locations.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records["locations.json"][0]))
        writer.writeheader()
        for record in records["locations.json"]:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (dict, list, bool))
                    else value
                    for key, value in record.items()
                }
            )


class PlannerDatasetTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.records = fixtureRecords()
        writeFixture(self.directory, self.records)
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)

        @event.listens_for(self.engine, "connect")
        def enableForeignKeys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")

        metadata.create_all(self.engine)
        with Session(self.engine) as session, session.begin():
            session.add(
                PlaceEntity(
                    id="station_donghae", name="동해역", kind="station", lat=37.5, lng=129.1
                )
            )

    def importRecords(self, dryRun=False):
        with Session(self.engine) as session, session.begin():
            return PlannerDatasetIngestionService.importDirectory(session, self.directory, dryRun)

    def test_lossless_roundtrip_links_and_existing_places_unchanged(self):
        report = self.importRecords()
        with Session(self.engine) as session:
            PlannerDatasetRepository.verify(session, report["datasetId"], self.records)
            station = session.get(
                PlannerLocationEntity, (report["datasetId"], "place-test-station")
            )
            self.assertEqual(station.canonicalPlaceId, "station_donghae")
            self.assertEqual(session.get(PlaceEntity, "station_donghae").lat, 37.5)
            member = session.scalar(select(PlannerLineStationEntity))
            self.assertEqual(member.stationId, "place-test-station")
        self.assertEqual(self.importRecords()["status"], "unchanged")

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.importRecords(True)["status"], "validated")
        with Session(self.engine) as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(PlannerDatasetEntity)), 0
            )

    def test_invalid_coordinates_and_route_flags_rejected(self):
        for latitude, longitude, ready, routing in [
            (0, 0, True, True),
            (37.5, None, True, True),
            (None, None, False, True),
        ]:
            with self.subTest(latitude=latitude, longitude=longitude, routing=routing):
                records = fixtureRecords()
                for item in (records["locations.json"][0], records["stations.json"][0]):
                    item.update(
                        latitude=latitude,
                        longitude=longitude,
                        coordinate_ready=ready,
                        routing_ready=routing,
                    )
                writeFixture(self.directory, records)
                with self.assertRaises(ValueError):
                    self.importRecords()

    def test_duplicate_ids_and_foreign_station_rejected(self):
        self.records["trains.json"][0]["arrival"]["location_id"] = "missing"
        writeFixture(self.directory, self.records)
        with self.assertRaisesRegex(ValueError, "unknown station"):
            self.importRecords()
        self.records = fixtureRecords()
        self.records["railway_lines.json"] *= 2
        writeFixture(self.directory, self.records)
        with self.assertRaisesRegex(ValueError, "duplicate ID"):
            self.importRecords()

    def test_csv_disagreement_rejected(self):
        path = self.directory / "locations.csv"
        path.write_text(path.read_text("utf-8").replace("37.498237", "37.6"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "differs"):
            readDataset(self.directory)

    def test_changed_snapshot_preserves_previous_snapshot(self):
        first = self.importRecords()
        self.records["trains.json"][0]["train_number"] = "00844"
        writeFixture(self.directory, self.records)
        second = self.importRecords()
        self.assertNotEqual(first["datasetId"], second["datasetId"])
        with Session(self.engine) as session:
            self.assertEqual(
                session.scalar(select(func.count()).select_from(PlannerDatasetEntity)), 2
            )

    def test_readback_failure_rolls_back_every_table(self):
        with patch.object(PlannerDatasetRepository, "verify", side_effect=ValueError("readback")):
            with self.assertRaisesRegex(ValueError, "readback"):
                self.importRecords()
        with Session(self.engine) as session:
            self.assertIsNone(session.scalar(select(PlannerDatasetEntity)))
            self.assertIsNone(session.scalar(select(PlannerLocationEntity)))

    def test_sql_tampering_detected_on_reimport(self):
        report = self.importRecords()
        with Session(self.engine) as session, session.begin():
            record = session.get(PlannerLocationEntity, (report["datasetId"], "place-test-station"))
            record.payload = {**record.payload, "description": "changed"}
        with self.assertRaisesRegex(ValueError, "round-trip"):
            self.importRecords()

    def test_sql_coordinate_tampering_detected_on_reimport(self):
        report = self.importRecords()
        with Session(self.engine) as session, session.begin():
            record = session.get(PlannerLocationEntity, (report["datasetId"], "place-test-station"))
            record.latitude = 0
        with self.assertRaisesRegex(ValueError, "column mismatch"):
            self.importRecords()

    def test_sql_missing_line_member_detected_on_reimport(self):
        self.importRecords()
        with Session(self.engine) as session, session.begin():
            session.delete(session.scalar(select(PlannerLineStationEntity)))
        with self.assertRaisesRegex(ValueError, "relationship mismatch"):
            self.importRecords()

    def test_migration_upgrade_downgrade_preserves_service_tables(self):
        path = Path(__file__).resolve().parents[2] / "NearEast_Backend/alembic/versions/0003_planner_datasets.py"
        spec = importlib.util.spec_from_file_location("planner_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        with self.engine.begin() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                migration.downgrade()
                self.assertNotIn("planner_datasets", inspect(connection).get_table_names())
                migration.upgrade()
                self.assertIn("planner_train_segments", inspect(connection).get_table_names())
        self.importRecords()
