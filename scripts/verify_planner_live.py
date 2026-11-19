import json
import secrets
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from neareast_api.core.config import Settings
from neareast_api.db.entities import UserEntity
from neareast_api.db.url import build_database_url
from neareast_api.main import create_app
from neareast_api.modules.planner.repository import loadPlannerLocations
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session


def main():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    settings = Settings.from_env()
    engine = create_engine(build_database_url(settings))
    email = f"planner-verification-{uuid4().hex}@example.com"
    try:
        with Session(engine) as session:
            records = loadPlannerLocations(session)
        origin = next(record for record in records if record["id"] == "station_donghae")
        target = next(record for record in records if record["kind"] == "transport_hub"
                      and record["routing_ready"])
        with TestClient(create_app(settings)) as client:
            signup = client.post("/api/v1/auth/signup", json={
                "email": email, "nickname": "verification", "password": secrets.token_urlsafe(24),
            })
            signup.raise_for_status()
            client.headers["X-CSRF-Token"] = signup.json()["csrfToken"]
            request = client.post("/api/v1/planning-requests", json={
                "source": "planner", "conditions": {
                    "travelDate": "2026-11-21", "startTime": "10:00", "endTime": "19:00",
                    "departurePlaceId": origin["id"], "requiredPlaceIds": [target["id"]],
                },
            })
            request.raise_for_status()
            generated = client.post(f"/api/v1/planning-requests/{request.json()['id']}/generations")
            if generated.status_code != 200:
                raise RuntimeError(f"Planner returned {generated.status_code}: {generated.json()}")
            result = generated.json()
            itinerary = result["itinerary"]
            if result["status"] != "feasible" or itinerary is None:
                raise RuntimeError("Expected a feasible walk between the test locations")
            saved = client.get(f"/api/v1/itineraries/{itinerary['id']}")
            saved.raise_for_status()
            leg = itinerary["legs"][0]
            if not leg["coordinates"] or not leg["distanceMeters"]:
                raise RuntimeError("Route geometry or distance missing")
            print(json.dumps({
                "status": result["status"], "generationStatus": generated.status_code,
                "savedStatus": saved.status_code, "provider": leg["source"],
                "durationMinutes": leg["durationMinutes"], "distanceMeters": leg["distanceMeters"],
                "geometryPoints": len(leg["coordinates"]),
                "origin": origin["name"], "destination": target["name"],
            }, ensure_ascii=False))
    finally:
        with Session(engine) as session:
            userId = session.scalar(select(UserEntity.id).where(UserEntity.email == email))
            if userId:
                session.execute(delete(UserEntity).where(UserEntity.id == userId))
                session.commit()
        engine.dispose()


if __name__ == "__main__":
    main()
