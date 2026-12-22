"""Checks against the Trip Planner API for the config flows.

PyTransportNSW returns placeholder data when a request fails, so it cannot tell a
bad API key or stop ID apart from a stop with no departures.
"""

from __future__ import annotations

from typing import Any

import requests

STOP_FINDER_URL = "https://api.transport.nsw.gov.au/v1/tp/stop_finder"


class InvalidAuth(ValueError):
    """The API rejected the key."""


class InvalidStop(ValueError):
    """The API knows no such stop."""


def find_stops(api_key: str, stop_id: str) -> list[dict[str, Any]]:
    """Return the locations the API knows for a stop ID. Blocking."""
    response = requests.get(
        STOP_FINDER_URL,
        params={
            "outputFormat": "rapidJSON",
            "coordOutputFormat": "EPSG:4326",
            "type_sf": "stop",
            "name_sf": stop_id,
            "TfNSWSF": "true",
        },
        headers={"Accept": "application/json", "Authorization": f"apikey {api_key}"},
        timeout=10,
    )
    if response.status_code == 401:
        raise InvalidAuth("API key rejected")
    response.raise_for_status()
    return response.json().get("locations") or []
