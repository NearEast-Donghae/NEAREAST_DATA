import unittest

from neareast_api.db.entities import KnowledgeDocumentEntity, PlaceEntity
from storage_support import createStorageApp

from neareast_data.freight_reference import FreightReferenceService


class FreightReferenceTests(unittest.TestCase):
    def sample(self):
        return """<p>25년 말 기준</p><table>
        <tr><th>시멘트</th><td>삼화, 도담</td></tr>
        <tr><th>컨테이너</th><td>오봉</td></tr>
        <tr><th>석탄</th><td>삼화, 묵호항</td></tr>
        <tr><th>철강</th><td>태금</td></tr>
        <tr><th>유류</th><td>온산</td></tr>
        <tr><th>광석</th><td>동해</td></tr></table>"""

    def test_parses_dispatch_list_without_inferring_passenger_or_closure_status(self):
        result = FreightReferenceService.parsePage(self.sample())
        self.assertEqual(result["stations"]["station_samhwa"], ["시멘트", "석탄"])
        self.assertNotIn("station_mukho", result["stations"])
        self.assertEqual(result["pageBasis"], ["25년 말 기준"])

    def test_changed_page_format_fails_instead_of_becoming_empty_list(self):
        with self.assertRaisesRegex(ValueError, "incomplete"):
            FreightReferenceService.parsePage("<p>삼화역</p>")

    def test_import_preserves_existing_railway_evidence_and_is_idempotent(self):
        app = createStorageApp()
        self.addCleanup(app.state.databaseEngine.dispose)
        with app.state.sessionFactory() as session:
            place = session.get(PlaceEntity, "station_samhwa")
            previous = place.passengerStop
            place.operatingInfo = {"railwayReference": {"identity": {"status": "sourceMissing"}}}
            source = FreightReferenceService.parsePage(self.sample())
            report = FreightReferenceService.importRecords(session, source)
            self.assertEqual(report["changedDocuments"], 3)
            document = session.get(KnowledgeDocumentEntity, "official_freight_station_samhwa")
            timestamp = document.updatedAt
            self.assertEqual(place.passengerStop, previous)
            self.assertEqual(
                place.operatingInfo["railwayReference"]["identity"]["status"], "sourceMissing"
            )
            self.assertEqual(
                place.operatingInfo["railwayReference"]["fields"]["freightService"]["status"],
                "present",
            )
            source["checkedAt"] = "2099-01-01T00:00:00+00:00"
            self.assertEqual(
                FreightReferenceService.importRecords(session, source)["changedDocuments"], 0
            )
            self.assertEqual(document.updatedAt, timestamp)

    def test_dry_run_leaves_documents_and_metadata_unchanged(self):
        app = createStorageApp()
        self.addCleanup(app.state.databaseEngine.dispose)
        with app.state.sessionFactory() as session:
            FreightReferenceService.importRecords(
                session, FreightReferenceService.parsePage(self.sample()), True
            )
            self.assertIsNone(
                session.get(KnowledgeDocumentEntity, "official_freight_station_samhwa")
            )
            self.assertFalse(session.dirty)
            self.assertFalse(session.new)
