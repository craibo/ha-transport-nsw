"""Tests for input validation and API key handling."""

from types import MappingProxyType
from unittest.mock import AsyncMock, Mock, patch

import pytest

from custom_components.transport_nsw import async_setup_entry
from custom_components.transport_nsw.config_flow import (
    DATA_SCHEMA,
    OPTIONS_SCHEMA,
    TransportNSWConfigFlow,
    TransportNSWOptionsFlow,
    TransportNSWSubentryFlowHandler,
)
from custom_components.transport_nsw.const import (
    CONF_ROUTE,
    CONF_STOP_ID,
    DOMAIN,
)
from custom_components.transport_nsw.coordinator import TransportNSWCoordinator
from homeassistant.const import CONF_API_KEY, CONF_NAME
from homeassistant.helpers.selector import TextSelectorType
from homeassistant.helpers.update_coordinator import UpdateFailed
from tests.common import MockConfigEntry

# Each of these would change the request if appended to the URL unencoded.
BAD_STOP_IDS = [
    "10101100&mode=any",
    "10101100#",
    "10101100?x=1",
    "1010%26x",
    "1010 1100",
    "../10101100",
    "",
    "1" * 33,
]


def _subentry_flow(hass):
    flow = TransportNSWSubentryFlowHandler()
    flow.hass = hass
    flow._get_entry = Mock(
        return_value=MockConfigEntry(domain=DOMAIN, data={CONF_API_KEY: "key"})
    )
    flow.async_show_form = Mock(side_effect=lambda **kw: kw)
    flow.async_create_entry = Mock(side_effect=lambda **kw: kw)
    return flow


def _options_flow(entry):
    flow = TransportNSWOptionsFlow(entry)
    flow.hass = Mock()
    flow.async_create_entry = Mock(side_effect=lambda **kw: kw)
    flow.async_show_form = Mock(side_effect=lambda **kw: kw)
    return flow


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_id", BAD_STOP_IDS)
async def test_subentry_flow_rejects_unsafe_stop_id(hass, stop_id):
    """Unsafe stop IDs are rejected without calling the API."""
    result = await _subentry_flow(hass).async_step_user({CONF_STOP_ID: stop_id})

    assert result["errors"] == {"base": "invalid_stop_id"}
    hass.async_add_executor_job.assert_not_called()


@pytest.mark.asyncio
async def test_subentry_flow_strips_stop_id(hass):
    """Surrounding whitespace is removed before use and storage."""
    hass.async_add_executor_job = AsyncMock(return_value=[{"id": "10101100"}])

    result = await _subentry_flow(hass).async_step_user({CONF_STOP_ID: " 10101100 "})

    assert result["data"][CONF_STOP_ID] == "10101100"
    assert hass.async_add_executor_job.call_args.args[2] == "10101100"


@pytest.mark.asyncio
@pytest.mark.parametrize("stop_id", BAD_STOP_IDS)
async def test_coordinator_refuses_stored_unsafe_stop_id(hass, stop_id):
    """A stored unsafe stop ID never reaches the API library."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_API_KEY: "key", CONF_STOP_ID: stop_id}
    )
    with patch("custom_components.transport_nsw.coordinator.TransportNSW"):
        coordinator = TransportNSWCoordinator(hass, entry)

    with pytest.raises(UpdateFailed, match="Invalid stop ID"):
        await coordinator._async_update_data()
    hass.async_add_executor_job.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("api_key", ["", "   ", "abc def", "abc\r\nX-Evil: 1"])
async def test_config_flow_rejects_malformed_api_key(hass, api_key):
    """Keys that cannot be sent in an HTTP header are rejected."""
    flow = TransportNSWConfigFlow()
    flow.hass = hass
    flow.async_show_form = Mock(side_effect=lambda **kw: kw)

    result = await flow.async_step_user({CONF_API_KEY: api_key})

    assert result["errors"] == {"base": "invalid_auth"}
    hass.async_add_executor_job.assert_not_called()


@pytest.mark.parametrize("schema", [DATA_SCHEMA, OPTIONS_SCHEMA])
def test_api_key_fields_are_password_inputs(schema):
    """The API key is masked in the UI."""
    selector = next(v for k, v in schema.schema.items() if k == CONF_API_KEY)

    assert selector.config["type"] == TextSelectorType.PASSWORD


@pytest.mark.asyncio
async def test_options_form_does_not_prefill_api_key():
    """The stored key is not sent back to the frontend."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_API_KEY: "secret"})

    result = await _options_flow(entry).async_step_init()

    assert "secret" not in str(
        [getattr(k, "description", None) for k in result["data_schema"].schema]
    )


@pytest.mark.asyncio
async def test_options_blank_api_key_keeps_current_and_filters():
    """A blank key keeps the old one, and legacy filters survive a save."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_API_KEY: "secret", CONF_STOP_ID: "1"},
        options={CONF_ROUTE: "T1", CONF_API_KEY: "secret"},
    )
    flow = _options_flow(entry)

    result = await flow.async_step_init({CONF_API_KEY: "", CONF_NAME: "Home"})

    assert result["data"] == {CONF_ROUTE: "T1", CONF_NAME: "Home"}
    saved = flow.hass.config_entries.async_update_entry.call_args.kwargs["data"]
    assert saved[CONF_API_KEY] == "secret"


@pytest.mark.asyncio
async def test_options_rejects_malformed_api_key():
    """A malformed replacement key is not saved."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_API_KEY: "secret"})
    flow = _options_flow(entry)

    result = await flow.async_step_init({CONF_API_KEY: "a b"})

    assert result["errors"] == {"base": "invalid_auth"}
    flow.hass.config_entries.async_update_entry.assert_not_called()


@pytest.mark.asyncio
async def test_setup_removes_api_key_from_options(hass):
    """Copies of the key left in options by earlier versions are removed."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_API_KEY: "secret"},
        options={CONF_API_KEY: "secret", CONF_NAME: "Home"},
    )
    entry.subentries = MappingProxyType({})
    hass.config_entries.async_update_entry = Mock()

    await async_setup_entry(hass, entry)

    hass.config_entries.async_update_entry.assert_called_once_with(
        entry, options={CONF_NAME: "Home"}
    )
