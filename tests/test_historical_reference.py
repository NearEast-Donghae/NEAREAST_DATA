import hashlib
import unittest
from unittest.mock import patch

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity
from storage_support import createStorageApp

from neareast_data.historical_reference import HistoricalReferenceService
from neareast_data.quality import DataQualityService


class HistoricalReferenceTests(unittest.TestCase):
    def records(self):
        image = b"reviewed-test-image"
        with patch(
            "neareast_data.historical_reference.REVIEWED_IMAGE_HASH",
            hashlib.sha256(image).hexdigest(),
        ):
            return HistoricalReferenceService.validateSources(
                image, "망상해수욕장역 2016년 7월 8일 ~ 8월 21일"
            )

    def test_changed_scan_requires_review(self):
        with self.assertRaisesRegex(ValueError, "image changed"):
            HistoricalReferenceService.validateSources(b"unreviewed", "")

    def test_stale_seasonal_notice_does_not_assert_current_passenger_service(self):
        app = createStorageApp()
        self.addCleanup(app.state.databaseEngine.dispose)
        with app.state.sessionFactory() as session:
            HistoricalReferenceService.importRecords(session, self.records())
            place = session.get(PlaceEntity, "station_mangsang_beach")
            document = session.get(KnowledgeDocumentEntity, "historical:" + place.id)
            fields = DataQualityService.auditPlace(place, document)["fields"]
            self.assertEqual(fields["railwayIdentity"]["status"], "present")
            self.assertEqual(fields["passengerService"]["status"], "notCollected")
            self.assertEqual(fields["closureStatus"]["status"], "notCollected")
            self.assertIn("현재도 매년 운영한다는 의미가 아닙니다", document.body)

    def test_historical_notice_replaces_unsupported_details_without_inventing_coordinates(self):
        app = createStorageApp()
        self.addCleanup(app.state.databaseEngine.dispose)
        with app.state.sessionFactory() as session:
            HistoricalReferenceService.importRecords(session, self.records())
            place = session.get(PlaceEntity, "heritage_pyeongneung")
            document = session.get(KnowledgeDocumentEntity, "historical:" + place.id)
            self.assertIsNone(place.lat)
            self.assertIsNone(place.lng)
            self.assertIn("1969년 6월 23일", document.body)
            self.assertNotIn("1962년에", document.body)
            evidence = place.operatingInfo["railwayReference"]["fields"]["closureStatus"][
                "evidence"
            ][0]
            self.assertEqual(evidence["effectiveDate"], "1969-06-23")
            self.assertEqual(
                HistoricalReferenceService.importRecords(session, self.records())[
                    "changedDocuments"
                ],
                0,
            )
