from backend.app.services.public_data import DataApiError, readSettings
from neareast_api.modules.planner.routing import RouteError
from neareast_api.modules.planner.tmap import TmapWalkingRouter as ApplicationRouter
from neareast_api.modules.planner.tmap import parseWalkingRoute as parseWalkingRoute

TMAP_KEY_NAME = "TMAP_API_KEY"


def readTmapKey():
    try:
        key = readSettings({TMAP_KEY_NAME})[TMAP_KEY_NAME]
    except DataApiError:
        raise RouteError("invalid_tmap_configuration") from None
    if not key:
        raise RouteError("missing_tmap_key")
    if not key.isascii() or any(not ("!" <= character <= "~") for character in key):
        raise RouteError("invalid_tmap_configuration")
    return key


class TmapWalkingRouter(ApplicationRouter):
    def __init__(self, places, client):
        super().__init__(places, client, "")

    def getRoute(self, originId, destinationId):
        self.apiKey = readTmapKey()
        return super().getRoute(originId, destinationId)
