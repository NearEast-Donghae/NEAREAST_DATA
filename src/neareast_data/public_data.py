import json
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode
from urllib.request import urlopen


class PublicDataApiError(RuntimeError):
    pass


class PublicDataClient:
    baseUrl = ""
    requestDefaults = {"_type": "json"}

    def __init__(self, key: str):
        if not key:
            raise ValueError("A public data service key is required")
        self.key = unquote(key)

    def fetchPage(self, operation: str, **parameters) -> dict:
        query = urlencode(
            {
                "serviceKey": self.key,
                **self.requestDefaults,
                "numOfRows": 100,
                **parameters,
            }
        )
        payload = self.requestPayload(operation, query)
        if not isinstance(payload, dict):
            raise PublicDataApiError(f"{operation}: invalid response object")
        result = payload.get("response", {})
        if result.get("header", {}).get("resultCode") not in ("0000", "00"):
            raise PublicDataApiError(f"{operation}: provider rejected the request")
        body = result.get("body")
        if not isinstance(body, dict):
            raise PublicDataApiError(f"{operation}: missing response body")
        return body

    def requestPayload(self, operation: str, query: str) -> dict:
        for attempt in range(3):
            try:
                with urlopen(f"{self.baseUrl}/{operation}?{query}", timeout=25) as response:
                    return json.load(response)
            except HTTPError as exception:
                if attempt == 2 or exception.code not in (429, 500, 502, 503, 504):
                    raise PublicDataApiError(f"{operation}: HTTP {exception.code}") from None
            except (URLError, TimeoutError, ValueError):
                # Transport exception URLs can contain the service key.
                if attempt == 2:
                    raise PublicDataApiError(
                        f"{operation}: transport or response format failure"
                    ) from None
            sleep(attempt + 1)
        raise PublicDataApiError(f"{operation}: retry limit exceeded")

    def listItems(self, operation: str, **parameters) -> list[dict]:
        records = []
        for pageNumber in range(1, 101):
            body = self.fetchPage(operation, pageNo=pageNumber, **parameters)
            items = (body.get("items") or {}).get("item", [])
            if isinstance(items, dict):
                items = [items]
            if not items:
                if len(records) < int(body.get("totalCount", 0)):
                    raise PublicDataApiError(f"{operation}: incomplete pagination")
                return records
            records.extend(items)
            if len(records) >= int(body.get("totalCount", len(records))):
                return records
        raise PublicDataApiError(f"{operation}: pagination limit exceeded")
