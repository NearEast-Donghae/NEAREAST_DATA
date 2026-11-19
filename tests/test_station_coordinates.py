import tempfile
import unittest
from datetime import date
from pathlib import Path

from neareast_api.db.entities import PlaceEntity
from storage_support import createStorageApp

from neareast_data.station_coordinates import StationCoordinateIngestionService


class StationCoordinateTests(unittest.TestCase):
    def setUp(self):
        self.app = createStorageApp()
        self.session = self.app.state.sessionFactory()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.addCleanup(self.app.state.databaseEngine.dispose)
        self.addCleanup(self.session.close)
        self.path = Path(self.directory.name) / "stations.csv"

    def writeCsv(self, rows, encoding="cp949"):
        self.path.write_text("지역본부,역명,위도,경도,출입구 개수\n" + rows, encoding=encoding)

    def test_cp949_import_preserves_station_metadata_and_other_stations(self):
        self.writeCsv("강원본부,묵호,37.5468825,129.1076845,1\n")
        place = self.session.get(PlaceEntity, "station_mukho")
        place.operatingInfo = {"existing": "keep"}
        report = StationCoordinateIngestionService.importCsv(
            self.session, self.path, date(2024, 4, 1)
        )
        self.assertEqual(report["matchedIds"], ["station_mukho"])
        self.assertEqual(len(report["missingFromFile"]), 6)
        self.assertAlmostEqual(place.lat, 37.5468825)
        self.assertAlmostEqual(place.lng, 129.1076845)
        self.assertEqual(place.operatingInfo["existing"], "keep")
        self.assertEqual(place.operatingInfo["stationCoordinates"]["referenceDate"], "2024-04-01")
        self.assertIsNone(self.session.get(PlaceEntity, "station_donghae").lat)
        checks = self.session.get(PlaceEntity, "station_donghae").operatingInfo[
            "coordinateSourceChecks"
        ]
        self.assertEqual(next(iter(checks.values()))["status"], "absentFromFile")
        self.assertEqual(self.session.get(PlaceEntity, "station_donghae").passengerStop, True)
        repeated = StationCoordinateIngestionService.importCsv(
            self.session, self.path, date(2024, 4, 1)
        )
        self.assertEqual(repeated["changedCoordinates"], 0)

    def test_utf8_dry_run_leaves_database_unchanged(self):
        self.writeCsv("강원본부,묵호역,37.5468825,129.1076845,1\n", "utf-8-sig")
        report = StationCoordinateIngestionService.importCsv(
            self.session, self.path, date(2024, 4, 1), True
        )
        self.assertEqual(report["changedCoordinates"], 1)
        self.assertIsNone(self.session.get(PlaceEntity, "station_mukho").lat)
        self.assertFalse(self.session.dirty)

    def test_swapped_coordinates_reject_entire_import(self):
        self.writeCsv("강원본부,묵호,37.5468825,129.1076845,1\n강원본부,동해,129.1,37.5,1\n")
        with self.assertRaisesRegex(ValueError, "outside Donghae"):
            StationCoordinateIngestionService.importCsv(self.session, self.path, date(2024, 4, 1))
        self.assertIsNone(self.session.get(PlaceEntity, "station_mukho").lat)

    def test_duplicate_station_is_rejected(self):
        self.writeCsv("강원본부,묵호,37.5468825,129.1076845,1\n강원본부,묵호역,37.55,129.11,1\n")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            StationCoordinateIngestionService.importCsv(self.session, self.path, date(2024, 4, 1))

    def test_railway_source_fills_missing_coordinate_without_replacing_existing(self):
        existing = self.session.get(PlaceEntity, "station_mukho")
        existing.lat, existing.lng = 37.5468825, 129.1076845
        self.session.commit()
        self.path.write_text(
            "역이름,위도좌표,경도좌표,입력일,주소\n"
            "동해역,37.498237,129.12391,2021-09-29,강원도 동해시 동해역길 69\n"
            "묵호역,37.545955,129.107776,2021-09-29,강원도 동해시 해안로 520\n",
            encoding="cp949",
        )
        report = StationCoordinateIngestionService.importCsv(
            self.session, self.path, date(2025, 7, 11), onlyMissing=True
        )
        self.assertEqual(report["skippedExistingIds"], ["station_mukho"])
        self.assertEqual(report["changedCoordinates"], 1)
        self.assertEqual(existing.lat, 37.5468825)
        place = self.session.get(PlaceEntity, "station_donghae")
        self.assertIn("15067652", place.sourceUrl)
        self.assertEqual(
            place.operatingInfo["stationCoordinates"]["sourceRecordDate"], "2021-09-29"
        )
