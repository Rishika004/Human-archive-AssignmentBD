"""Google Places API (New) Text Search."""
from __future__ import annotations

import httpx

URL = "https://places.googleapis.com/v1/places:searchText"
FIELD_MASK = ",".join(
    "places." + f
    for f in ["id", "displayName", "formattedAddress", "nationalPhoneNumber", "websiteUri",
              "rating", "userRatingCount", "types", "googleMapsUri", "businessStatus"]
)


class QuotaError(Exception):
    pass


def text_search(query: str, api_key: str, client: httpx.Client) -> list[dict]:
    r = client.post(
        URL,
        headers={"X-Goog-Api-Key": api_key, "X-Goog-FieldMask": FIELD_MASK},
        json={"textQuery": query, "pageSize": 20, "regionCode": "IN"},
        timeout=20,
    )
    if r.status_code == 429 or (r.status_code == 403 and "quota" in r.text.lower()):
        raise QuotaError(f"Google Places quota exceeded ({r.status_code})")
    if r.status_code == 403:
        raise QuotaError(f"Google Places refused the key (403): {r.text[:200]}")
    r.raise_for_status()
    return [p for p in r.json().get("places", []) if p.get("businessStatus", "OPERATIONAL") == "OPERATIONAL"]
