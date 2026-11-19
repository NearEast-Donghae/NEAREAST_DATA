import argparse
import json
from pathlib import Path

from dotenv import load_dotenv
from neareast_api.core.config import Settings
from neareast_api.db.url import build_database_url
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from neareast_data.quality import DataQualityService


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only field-level content quality audit")
    parser.add_argument("--details", action="store_true", help="Include individual field evidence")
    parser.add_argument("--max-age-days", type=int, default=180, dest="maximumAgeDays")
    parser.add_argument(
        "--require",
        nargs="+",
        default=[],
        dest="requiredFields",
        choices=[
            "coordinates",
            "hours",
            "closure",
            "fees",
            "contact",
            "parking",
            "reservation",
            "pets",
            "accessibility",
            "railwayIdentity",
        ],
        help="Exit with code 2 when an applicable required field is unavailable",
    )
    arguments = parser.parse_args()
    if arguments.maximumAgeDays < 1:
        parser.error("--max-age-days must be positive")
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with Session(engine) as session:
            report = DataQualityService.audit(session, arguments.maximumAgeDays)
        violations = [
            {"placeId": item["placeId"], "field": fieldName, "status": result["status"]}
            for item in report["items"]
            for fieldName, result in item["fields"].items()
            if fieldName in arguments.requiredFields
            and result["status"] not in ("present", "notApplicable")
        ]
        if arguments.requiredFields:
            report["requiredFieldViolations"] = violations
        if not arguments.details:
            report.pop("items")
        print(json.dumps(report, ensure_ascii=True, indent=2))
        if violations:
            raise SystemExit(2)
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
