"""Tests for credential and stop checks against the Trip Planner API."""

from unittest.mock import AsyncMock, Mock, patch

import pytest
import requests

from custom_components.transport_nsw.api import InvalidAuth, find_stops
from custom_components.transport_nsw.config_flow import (
    TransportNSWConfigFlow,
    TransportNSWOptionsFlow,
    TransportNSWSubentryFlowHandler,
)
from custom_components.transport_nsw.const import CONF_STOP_ID, DOMAIN
from homeassistant.const import CONF_API_KEY
from tests.common import MockConfigEntry

GET = "custom_components.transport_nsw.api.requests.get"


def _response(status=200, body=None):
    response = Mock(status_code=status)
    response.json.return_value = {} if body is None else body
    if status >= 400:
        response.raise_for_status.side_effect = requests.HTTPError(str(status))
    return response


def _real_executor(hass):
    hass.async_add_executor_job = AsyncMock(side_effect=lambda func, *a: func(*a))
    return hass


def test_find_stops_returns_locations_and_encodes_query():
    """The stop ID is sent as a parameter, never built into the URL."""
    body = {"locations": [{"id": "10101100"}]}
    with patch(GET, return_value=_response(body=body)) as get:
        assert find_stops("key", "10101100") == [{"id": "10101100"}]

    assert get.call_args.args[0].endswith("/stop_finder")
    assert get.call_args.kwargs["params"]["name_sf"] == "10101100"
    assert get.call_args.kwargs["headers"]["Authorization"] == "apikey key"
    assert get.call_args.kwargs["timeout"]


def test_find_stops_raises_invalid_auth_on_401():
    """A rejected key is reported as such."""
    with patch(GET, return_value=_response(401)), pytest.raises(InvalidAuth):
        find_stops("key", "10101100")


@pytest.mark.parametrize("status", [403, 429, 500])
def test_find_stops_raises_on_other_http_errors(status):
    """Other failures are not mistaken for a bad key."""
    with patch(GET, return_value=_response(status)), pytest.raises(requests.HTTPError):
        find_stops("key", "10101100")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("response", "error"),
    [
        (_response(401), "invalid_auth"),
        (_response(500), "cannot_connect"),
        (requests.ConnectionError("down"), "cannot_connect"),
    ],
)
async def test_config_flow_reports_api_failures(hass, response, error):
    """Setup is refused when the API does not accept the key."""
    flow = TransportNSWConfigFlow()
    flow.hass = _real_executor(hass)
    flow.async_show_form = Mock(side_effect=lambda **kw: kw)

    with patch(GET, side_effect=[response]):
        result = await flow.async_step_user({CONF_API_KEY: "key"})

    assert result["errors"] == {"base": error}


@pytest.mark.asyncio
@pytest.mark.parametrize("step", ["async_step_user", "async_step_reconfigure"])
@pytest.mark.parametrize(
    ("response", "error"),
    [
        (_response(401), "invalid_auth"),
        (_response(body={"locations": []}), "stop_not_found"),
        (_response(body={}), "stop_not_found"),
        (requests.Timeout("slow"), "cannot_connect"),
    ],
)
async def test_stop_flows_report_api_failures(hass, step, response, error):
    """Stops are not saved when the key or stop ID is not accepted."""
    flow = TransportNSWSubentryFlowHandler()
    flow.hass = _real_executor(hass)
    flow._get_entry = Mock(
        return_value=MockConfigEntry(domain=DOMAIN, data={CONF_API_KEY: "key"})
    )
    flow._get_reconfigure_subentry = Mock(return_value=Mock(data={}))
    flow.async_show_form = Mock(side_effect=lambda **kw: kw)

    with patch(GET, side_effect=[response]):
        result = await getattr(flow, step)({CONF_STOP_ID: "999"})

    assert result["errors"] == {"base": error}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "error"), [(401, "invalid_auth"), (500, "cannot_connect")]
)
async def test_options_rejects_key_the_api_refuses(hass, status, error):
    """A replacement key is checked before it is saved."""
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_API_KEY: "old"})
    flow = TransportNSWOptionsFlow(entry)
    flow.hass = _real_executor(hass)
    flow.hass.config_entries.async_update_entry = Mock()
    flow.async_show_form = Mock(side_effect=lambda **kw: kw)

    with patch(GET, return_value=_response(status)):
        result = await flow.async_step_init({CONF_API_KEY: "new"})

    assert result["errors"] == {"base": error}
    flow.hass.config_entries.async_update_entry.assert_not_called()


@pytest.mark.asyncio
async def test_reconfigure_rejects_unsafe_stop_id(hass):
    """Reconfiguring cannot introduce an unsafe stop ID."""
    flow = TransportNSWSubentryFlowHandler()
    flow.hass = hass
    flow._get_reconfigure_subentry = Mock(return_value=Mock(data={}))
    flow.async_show_form = Mock(side_effect=lambda **kw: kw)

    result = await flow.async_step_reconfigure({CONF_STOP_ID: "1&x=2"})

    assert result["errors"] == {"base": "invalid_stop_id"}
    hass.async_add_executor_job.assert_not_called()
