from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from neareast_api.core.config import Settings
from neareast_api.db.url import build_database_url
from neareast_api.modules.planner.repository import loadPlannerLocations
from neareast_api.modules.planner.routing import (
    Coordinate as Coordinate, TravelMode as TravelMode, RoutePlace as RoutePlace,
    RouteLeg as RouteLeg, RouteResult as RouteResult, RouteError as RouteError,
    validCoordinate as validCoordinate, buildTravelTimeMatrix as buildTravelTimeMatrix,
    routePlacesFromRecords,
)


def loadRoutePlaces(records=None):
    if records is not None:
        return routePlacesFromRecords(records)
    load_dotenv()
    engine = create_engine(build_database_url(Settings.from_env()))
    try:
        with Session(engine) as session:
            return routePlacesFromRecords(loadPlannerLocations(session))
    finally:
        engine.dispose()
