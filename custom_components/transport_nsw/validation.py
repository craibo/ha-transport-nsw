"""Validation of user-supplied values before they are sent to the API."""

from __future__ import annotations

import re

# PyTransportNSW appends the stop ID to the request URL without encoding it, so
# anything that could change the query (&, #, ?, %, spaces) must be rejected.
_STOP_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,32}")

# The API key is sent in an HTTP header: printable ASCII without whitespace.
_API_KEY_PATTERN = re.compile(r"[!-~]+")


def is_valid_stop_id(stop_id: str) -> bool:
    """Return True if the stop ID is safe to place in the request URL."""
    return _STOP_ID_PATTERN.fullmatch(stop_id) is not None


def is_valid_api_key(api_key: str) -> bool:
    """Return True if the API key can be sent in an HTTP header."""
    return _API_KEY_PATTERN.fullmatch(api_key) is not None
