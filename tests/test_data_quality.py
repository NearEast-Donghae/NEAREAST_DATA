import unittest

from neareast_api.db.entities import PlaceEntity
from storage_support import createStorageApp

from neareast_data.quality import DataQualityService, freshness
from neareast_data.railway_reference import RailwayReferenceService
from neareast_data.tourism import TourismIngestionService


class DataQualityTests(unittest.TestCase):
    def test_missing_and_uncollected_and_failed_sources_are_distinct(self):
        source = {"intro": {}, "collection": {"detailIntro2": "success"}}
        self.assertEqual(DataQualityService.tourismField(source, "fees")["status"], "notCollected")
        source["collection"]["detailInfo2"] = "failed"
        self.assertEqual(DataQualityService.tourismField(source, "fees")["status"], "failed")
        source["collection"]["detailInfo2"] = "success"
        self.assertEqual(DataQualityService.tourismField(source, "fees")["status"], "sourceMissing")

    def test_free_admission_is_not_assumed_from_parking_or_missing_values(self):
        source = {
            "intro": {},
            "collection": {"detailIntro2": "success", "detailInfo2": "success"},
            "repeat": [{"infoname": "주차요금", "infotext": "무료"}],
        }
        self.assertEqual(DataQualityService.tourismField(source, "fees")["status"], "sourceMissing")
        source["repeat"].append({"infoname": "입장료", "infotext": "성인 5,000원, 어린이 무료"})
        result = DataQualityService.tourismField(source, "fees")
        self.assertEqual(result["status"], "present")
        self.assertEqual(len(result["evidence"]), 1)
        self.assertIn("5,000", result["evidence"][0]["value"])

    def test_numeric_zero_and_explicit_no_pets_are_values(self):
        self.assertEqual(
            DataQualityService.tourismField({"intro": {"usefee": 0}}, "fees")["status"], "present"
        )
        self.assertEqual(
            DataQualityService.tourismField({"intro": {"chkpet": "불가"}}, "pets")["status"],
            "present",
        )
        self.assertEqual(
            DataQualityService.tourismField({"intro": {"chkpet": "정보없음"}}, "pets")["status"],
            "notCollected",
        )

    def test_recent_import_does_not_make_old_source_fresh(self):
        self.assertEqual(
            freshness({"sourceRecordDate": "2021-09-29", "importedAt": "2099-01-01"}, 180)[
                "status"
            ],
            "stale",
        )
        self.assertEqual(freshness({}, 180)["status"], "unknown")

    def test_audit_is_read_only_and_keeps_historical_completeness_unknown(self):
        app = createStorageApp()
        self.addCleanup(app.state.databaseEngine.dispose)
        with app.state.sessionFactory() as session:
            report = DataQualityService.audit(session)
            self.assertFalse(report["railwayScope"]["historicalCompletenessVerified"])
            self.assertIn("heritage_pyeongneung", report["railwayScope"]["expectedCatalogIds"])
            self.assertFalse(session.dirty)
            self.assertFalse(session.new)

    def test_station_code_absence_does_not_change_passenger_status(self):
        app = createStorageApp()
        self.addCleanup(app.state.databaseEngine.dispose)
        with app.state.sessionFactory() as session:
            place = session.get(PlaceEntity, "station_chuam")
            previous = place.passengerStop
            report = RailwayReferenceService.importRecords(
                session, [{"nodename": "묵호", "nodeid": "NAT601545"}]
            )
            self.assertIn("station_chuam", report["absentIds"])
            self.assertEqual(place.passengerStop, previous)
            self.assertEqual(
                place.operatingInfo["railwayReference"]["identity"]["status"], "sourceMissing"
            )
            self.assertEqual(
                DataQualityService.auditPlace(place, None)["fields"]["closureStatus"]["status"],
                "notCollected",
            )

    def test_invalid_source_coordinates_remain_excluded(self):
        place = PlaceEntity(
            id="test", name="test", kind="poi", lat=None, lng=None, operatingInfo={}
        )
        self.assertEqual(
            DataQualityService.coordinates(place, {"coordinateStatus": "invalid"})["status"],
            "invalid",
        )
        self.assertEqual(DataQualityService.coordinates(place, {})["status"], "notCollected")

    def test_repeat_pricing_is_in_embedding_text_and_order_is_stable(self):
        record = {
            "common": {
                "contentid": "126666",
                "contenttypeid": "12",
                "title": "동굴",
                "overview": "관광지 설명",
                "addr1": "동해시 동굴로",
            },
            "intro": {},
            "repeat": [
                {"serialnum": "4", "infoname": "주차요금", "infotext": "1,000원"},
                {"serialnum": "1", "infoname": "입장료", "infotext": "성인 5,000원"},
            ],
        }
        first = TourismIngestionService.prepareRecord(record)
        record["repeat"].reverse()
        second = TourismIngestionService.prepareRecord(record)
        self.assertEqual(first["body"], second["body"])
        self.assertIn("입장료: 성인 5,000원", first["body"])
        self.assertEqual(first["metadata"]["collection"]["detailInfo2"], "success")
