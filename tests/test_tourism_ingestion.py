import unittest
from unittest.mock import patch

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity
from sqlalchemy import func, select
from storage_support import createStorageApp

from neareast_data.tourism import TourismApiError, TourismClient, TourismIngestionService


class TourismIngestionTests(unittest.TestCase):
    def setUp(self):
        self.app = createStorageApp()
        self.session = self.app.state.sessionFactory()
        self.addCleanup(self.app.state.databaseEngine.dispose)
        self.addCleanup(self.session.close)

    def record(self, contentId="126666"):
        return {
            "common": {
                "contentid": contentId,
                "contenttypeid": "12",
                "title": "천곡황금박쥐동굴",
                "overview": "<p>테스트용 동굴 설명</p><br>자연 관찰",
                "addr1": "강원특별자치도 동해시 동굴로 50",
                "mapy": "37.5173",
                "mapx": "129.1097",
                "modifiedtime": "20261111084802",
            },
            "intro": {"usetime": "08:30~18:00", "restdate": "연중무휴"},
        }

    def test_import_preserves_existing_ids_and_aliases(self):
        originalCount = self.session.scalar(select(func.count()).select_from(PlaceEntity))
        report = TourismIngestionService.importRecords(self.session, [self.record()])
        self.assertEqual(report["newPlaces"], 0)
        self.assertEqual(
            self.session.scalar(select(func.count()).select_from(PlaceEntity)), originalCount
        )
        place = self.session.get(PlaceEntity, "poi_cheongok_cave")
        self.assertIn("천곡동굴", place.aliases)
        self.assertAlmostEqual(place.lat, 37.5173)
        self.assertAlmostEqual(place.lng, 129.1097)
        self.assertEqual(place.operatingInfo["tourApi"]["liveStatus"], "unknown")
        document = self.session.get(KnowledgeDocumentEntity, "tourapi:126666")
        self.assertIn("08:30~18:00", document.body)
        self.assertNotIn("<p>", document.body)
        self.assertEqual(document.places, [place.id])
        self.assertIn("data.go.kr", document.sourceUrl)

    def test_reimport_does_not_change_document_timestamp_or_duplicate(self):
        first = TourismIngestionService.importRecords(self.session, [self.record("123456")])
        self.assertEqual(first["newPlaces"], 1)
        timestamp = self.session.get(KnowledgeDocumentEntity, "tourapi:123456").updatedAt
        second = TourismIngestionService.importRecords(self.session, [self.record("123456")])
        self.assertEqual(second["newPlaces"], 0)
        self.assertEqual(second["changedDocuments"], 0)
        self.assertEqual(
            self.session.get(KnowledgeDocumentEntity, "tourapi:123456").updatedAt, timestamp
        )

    def test_dry_run_does_not_modify_database(self):
        original = self.session.get(KnowledgeDocumentEntity, "poi_cheongok_cave").body
        report = TourismIngestionService.importRecords(self.session, [self.record()], dryRun=True)
        self.assertEqual(report["changedDocuments"], 1)
        self.assertEqual(
            self.session.get(KnowledgeDocumentEntity, "poi_cheongok_cave").body, original
        )
        self.assertFalse(self.session.dirty)

    def test_invalid_record_prevents_partial_import(self):
        valid, invalid = self.record("123456"), self.record("789012")
        invalid["common"]["addr1"] = "강원특별자치도 삼척시"
        with self.assertRaisesRegex(ValueError, "outside Donghae"):
            TourismIngestionService.importRecords(self.session, [valid, invalid])
        self.assertIsNone(self.session.get(PlaceEntity, "poi_tourapi_123456"))

    def test_wrong_city_is_rejected_and_invalid_coordinates_are_not_saved(self):
        invalid = self.record()
        invalid["common"]["addr1"] = "강원특별자치도 삼척시"
        with self.assertRaisesRegex(ValueError, "outside Donghae"):
            TourismIngestionService.prepareRecord(invalid)
        for latitude, longitude in [("nan", "129.1"), ("129.1", "37.5"), ("19.69", "117.99")]:
            invalid = self.record()
            invalid["common"]["mapy"], invalid["common"]["mapx"] = latitude, longitude
            prepared = TourismIngestionService.prepareRecord(invalid)
            self.assertIsNone(prepared["lat"])
            self.assertIsNone(prepared["lng"])
            self.assertEqual(prepared["metadata"]["coordinateStatus"], "invalid")

    def test_client_fetches_all_pages_and_rejects_incomplete_response(self):
        client = TourismClient("test-not-a-real-key")
        pages = [
            {"items": {"item": [{"contentid": "1"}]}, "totalCount": 2},
            {"items": {"item": [{"contentid": "2"}]}, "totalCount": 2},
        ]
        with patch.object(client, "fetchPage", side_effect=pages):
            self.assertEqual(len(client.listItems("areaBasedList2")), 2)
        with patch.object(client, "fetchPage", return_value={"items": "", "totalCount": 2}):
            with self.assertRaisesRegex(TourismApiError, "incomplete"):
                client.listItems("areaBasedList2")

    def test_transport_error_does_not_expose_key(self):
        from urllib.error import URLError

        with patch(
            "neareast_data.public_data.urlopen", side_effect=URLError("secret-key")
        ):
            with self.assertRaises(TourismApiError) as caught:
                TourismClient("secret-key").fetchPage("detailCommon2", contentId="1")
        self.assertNotIn("secret-key", str(caught.exception))

    def test_transient_http_error_retries_but_authorization_error_does_not(self):
        import io
        from urllib.error import HTTPError

        response = io.BytesIO(
            b'{"response":{"header":{"resultCode":"0000"},"body":{"totalCount":0}}}'
        )
        with patch("neareast_data.public_data.sleep"):
            with patch(
                "neareast_data.public_data.urlopen",
                side_effect=[HTTPError("secret-key", 503, "temporary", {}, None), response],
            ) as request:
                self.assertEqual(
                    TourismClient("test-key").fetchPage("detailInfo2")["totalCount"], 0
                )
                self.assertEqual(request.call_count, 2)
            with patch(
                "neareast_data.public_data.urlopen",
                side_effect=HTTPError("secret-key", 401, "unauthorized", {}, None),
            ) as request:
                with self.assertRaisesRegex(TourismApiError, "HTTP 401"):
                    TourismClient("test-key").fetchPage("detailInfo2")
                self.assertEqual(request.call_count, 1)
