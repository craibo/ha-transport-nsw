"""Test helpers.

pytest-homeassistant-custom-component pins an exact Home Assistant version and
has no release for the minimum version supported here, so the one helper the
tests need lives in this module.
"""

from types import MappingProxyType
from typing import Any

from homeassistant.config_entries import ConfigEntry


class MockConfigEntry(ConfigEntry):
    """Config entry with defaults suitable for tests."""

    def __init__(
        self,
        *,
        domain: str,
        data: dict[str, Any],
        options: dict[str, Any] | None = None,
        title: str = "Mock Title",
        unique_id: str | None = None,
        entry_id: str | None = None,
    ) -> None:
        """Initialize the entry."""
        super().__init__(
            discovery_keys=MappingProxyType({}),
            domain=domain,
            entry_id=entry_id,
            data=data,
            minor_version=1,
            options=options or {},
            source="user",
            subentries_data=None,
            title=title,
            unique_id=unique_id,
            version=1,
        )

    def add_to_hass(self, hass) -> None:
        """Register the entry with a mocked Home Assistant."""
        hass.config_entries._entries[self.entry_id] = self
