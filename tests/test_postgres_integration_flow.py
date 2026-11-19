import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity
from neareast_api.db.planner_entities import PlannerLocationEntity
from neareast_api.db.seed import exportSeed, importSeed, readSeed
from neareast_api.modules.planner.routing import RouteResult
from neareast_api.modules.planner.service import PlannerService, optimizePlan
from sqlalchemy import func, select
from storage_support import createStorageApp
from test_planner_dataset import fixtureRecords, writeFixture

from neareast_data.catalog import canonicalPlaceId, syncPlannerCatalog
from neareast_data.merge_policy import (
    mergeCoordinates,
    preserveKnowledge,
    writeSourceDocument,
)
from neareast_data.planner_dataset import PlannerDatasetIngestionService


class IntegrationFlowTests(unittest.TestCase):
    def setUp(self):
        self.app = createStorageApp()
        self.addCleanup(self.app.state.databaseEngine.dispose)
        self.session = self.app.state.sessionFactory()
        self.addCleanup(self.session.close)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def catalog(self):
        records = fixtureRecords()
        other = records["locations.json"][1]
        other.update(latitude=37.50, longitude=129.12, coordinate_ready=True,
                     routing_ready=True, visit_allowed=True)
        writeFixture(self.root, records)
        PlannerDatasetIngestionService.importDirectory(self.session, self.root)
        syncPlannerCatalog(self.session)
        self.session.commit()
        return canonicalPlaceId(self.session, "place-unknown")

    def test_knowledge_union_keeps_upstream_and_public_sources_on_reimport(self):
        old = self.session.get(KnowledgeDocumentEntity, "poi_nongoldam").body
        self.assertEqual(preserveKnowledge(self.session), 4)
        for _ in range(2):
            writeSourceDocument(self.session, "tourapi", "123", "Public title", "Public body",
                                "poi", ["poi_nongoldam"], ["alias"], "https://example.org/source")
            self.session.commit()
        self.assertEqual(self.session.get(KnowledgeDocumentEntity, "poi_nongoldam").body, old)
        self.assertEqual(self.session.get(KnowledgeDocumentEntity, "preserved:poi_nongoldam").body, old)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(KnowledgeDocumentEntity)
                                            .where(KnowledgeDocumentEntity.id == "tourapi:123")), 1)

    def test_coordinate_sources_and_dates_prevent_regression(self):
        place = self.session.get(PlaceEntity, "station_donghae")
        mergeCoordinates(place, 37.5, 129.1, "official", "2026-11-01", 90)
        self.assertFalse(mergeCoordinates(place, None, None, "missing", "2026-11-20", 100))
        self.assertFalse(mergeCoordinates(place, 37.4, 129.0, "older", "2024-01-01", 90))
        self.assertFalse(mergeCoordinates(place, 37.4, 129.0, "weaker", "2027-01-01", 70))
        self.assertEqual((place.lat, place.lng), (37.5, 129.1))

    def test_fixed_destination_and_roundtrip_are_respected(self):
        identifiers = ["start", "a", "b"]
        records = [{"id": identifier, "default_stay_minutes": 1} for identifier in identifiers]
        matrix = {"mode": "walk", "source": "tmap", "placeIds": identifiers,
                  "durationSeconds": {left: {right: 0 if left == right else 60
                                              for right in identifiers} for left in identifiers}}
        fixed = optimizePlan("start", ["a", "b"], 600, matrix, records, "a")
        self.assertEqual(fixed["visitOrder"], ["start", "b", "a"])
        returned = optimizePlan("start", ["a", "b"], 600, matrix, records, "start")
        self.assertEqual(returned["visitOrder"][0], returned["visitOrder"][-1])
        self.assertEqual(returned["totalTravelSeconds"], 180)
        self.assertEqual(returned["totalSeconds"], 300)

    def test_sql_catalog_maps_all_ids_without_mutating_original_payloads(self):
        target = self.catalog()
        before = self.session.get(PlannerLocationEntity, (
            self.session.scalar(select(PlannerLocationEntity.datasetId)), "place-unknown",
        )).payload
        report = syncPlannerCatalog(self.session)
        self.assertEqual(report["unmapped"], 0)
        self.assertEqual(canonicalPlaceId(self.session, "place-test-station"), "station_donghae")
        self.assertEqual(canonicalPlaceId(self.session, "place-unknown"), target)
        self.assertEqual(before["id"], "place-unknown")

    def test_public_seed_roundtrip_idempotence_and_private_table_exclusion(self):
        self.catalog()
        path = self.root / "public.seed.gz"
        with self.app.state.databaseEngine.begin() as connection:
            report = exportSeed(connection, path)
        bundle = readSeed(path)
        self.assertFalse({"users", "auth_sessions", "messages", "conversations", "itineraries"} & set(bundle))
        other = createStorageApp(seed=False)
        self.addCleanup(other.state.databaseEngine.dispose)
        with other.state.databaseEngine.begin() as connection:
            importSeed(connection, path)
            importSeed(connection, path)
            self.assertEqual(connection.execute(select(func.count()).select_from(PlaceEntity)).scalar(),
                             report["counts"]["places"])
        self.assertEqual(readSeed(path), bundle)

    def test_generated_plan_uses_sql_and_can_be_saved_with_ownership(self):
        target = self.catalog()
        client = TestClient(self.app)
        signup = client.post("/api/v1/auth/signup", json={
            "email": "planner@example.com", "nickname": "planner", "password": "safe-test-password",
        })
        client.headers["X-CSRF-Token"] = signup.json()["csrfToken"]
        saved = client.post("/api/v1/saved/places", json={"placeId": "place-unknown"})
        self.assertIn(saved.status_code, (200, 201), saved.text)
        self.assertEqual(saved.json()["placeId"], target)
        conditions = {"travelDate": "2026-11-21", "startTime": "10:00", "endTime": "12:00",
                      "departurePlaceId": "place-test-station", "requiredPlaceIds": ["place-unknown"]}
        request = client.post("/api/v1/planning-requests", json={"source": "planner", "conditions": conditions})
        self.assertEqual(request.status_code, 201, request.text)
        identifier = request.json()["id"]
        self.assertEqual(request.json()["conditions"]["departurePlaceId"], "station_donghae")

        class Provider:
            def getRoute(self, originId, destinationId):
                return RouteResult(originId, destinationId, "walk", "tmap", 120, 150,
                                   (((129.1, 37.5), (129.12, 37.50)),))

        original = PlannerService.generate

        def generate(session, conditions, settings):
            return original(session, conditions, settings, Provider())

        with patch.object(PlannerService, "generate", side_effect=generate):
            response = client.post(f"/api/v1/planning-requests/{identifier}/generations")
        self.assertEqual(response.status_code, 200, response.text)
        itinerary = response.json()["itinerary"]
        self.assertEqual(itinerary["legs"][0]["toPlaceId"], target)
        self.assertEqual(itinerary["planningRequestId"], identifier)
        self.assertEqual(client.get("/api/v1/itineraries/" + itinerary["id"]).status_code, 200)
        anonymous = TestClient(self.app)
        self.assertEqual(anonymous.get("/api/v1/itineraries/" + itinerary["id"]).status_code, 401)
        second = anonymous.post("/api/v1/auth/signup", json={
            "email": "other@example.com", "nickname": "other", "password": "safe-test-password",
        })
        self.assertEqual(second.status_code, 201)
        self.assertEqual(anonymous.get("/api/v1/itineraries/" + itinerary["id"]).status_code, 404)
