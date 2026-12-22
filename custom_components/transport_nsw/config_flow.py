"""Config flow for Transport NSW integration."""

from __future__ import annotations

import logging
from typing import Any

import probatio as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_API_KEY, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import InvalidAuth, InvalidStop, find_stops
from .const import (
    CONF_DESTINATION,
    CONF_ROUTE,
    CONF_STOP_ID,
    DEFAULT_NAME,
    DOMAIN,
    SUBENTRY_TYPE_STOP,
)
from .validation import is_valid_api_key, is_valid_stop_id

_LOGGER = logging.getLogger(__name__)


def _generate_subentry_title(data: dict[str, Any]) -> str:
    """Generate descriptive title for subentry with route/destination context."""
    # Check for custom name first (highest priority)
    custom_name = data.get(CONF_NAME, "").strip()
    if custom_name:
        return custom_name

    stop_id = data[CONF_STOP_ID]
    route = data.get(CONF_ROUTE, "").strip()
    destination = data.get(CONF_DESTINATION, "").strip()

    # Generate contextual title based on available information
    title_parts = [f"Stop {stop_id}"]

    if route and destination:
        title_parts.append(f"({route} → {destination})")
    elif route:
        title_parts.append(f"(Route {route})")
    elif destination:
        title_parts.append(f"(→ {destination})")

    return " ".join(title_parts)


API_KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

# Main entry schema - API key and optional name
DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_KEY): API_KEY_SELECTOR,
        vol.Optional(CONF_NAME, default=""): TextSelector(),
    }
)

# Subentry schema - stop details
SUBENTRY_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_STOP_ID): TextSelector(),
        vol.Optional(CONF_NAME, default=""): TextSelector(),
        vol.Optional(CONF_ROUTE, default=""): TextSelector(),
        vol.Optional(CONF_DESTINATION, default=""): TextSelector(),
    }
)

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_API_KEY, default=""): API_KEY_SELECTOR,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): TextSelector(),
    }
)


async def _async_find_stops(
    hass: HomeAssistant, api_key: str, stop_id: str
) -> list[dict[str, Any]]:
    """Look up a stop, turning request failures into ValueError."""
    try:
        return await hass.async_add_executor_job(find_stops, api_key, stop_id)
    except InvalidAuth:
        raise
    except Exception as exc:
        _LOGGER.error("Error connecting to Transport NSW API: %s", exc)
        raise ValueError("Cannot connect to Transport NSW API") from exc


async def validate_input(hass: HomeAssistant, data: dict[str, Any]) -> dict[str, Any]:
    """Validate the user input allows us to connect.

    Data has the keys from DATA_SCHEMA with values provided by the user.
    """
    api_key = data[CONF_API_KEY]
    custom_name = data.get(CONF_NAME, "").strip()

    # Central Station: any request shows whether the API accepts the key
    await _async_find_stops(hass, api_key, "10101100")

    # Generate entry title
    if custom_name:
        title = custom_name
    else:
        # Generate intelligent default with last 4 characters of API key for uniqueness
        api_suffix = api_key[-4:] if len(api_key) >= 4 else api_key
        title = f"{DEFAULT_NAME} ({api_suffix})"

    return {"title": title}


async def validate_subentry_input(
    hass: HomeAssistant, api_key: str, data: dict[str, Any]
) -> dict[str, Any]:
    """Validate the subentry input allows us to connect.

    Data has the keys from SUBENTRY_SCHEMA with values provided by the user.
    """
    if not await _async_find_stops(hass, api_key, data[CONF_STOP_ID]):
        raise InvalidStop("Stop not found")

    # Generate enhanced title for the subentry
    return {"title": _generate_subentry_title(data)}


class TransportNSWConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Transport NSW."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            user_input = {
                **user_input,
                CONF_API_KEY: user_input[CONF_API_KEY].strip(),
            }
            if not is_valid_api_key(user_input[CONF_API_KEY]):
                errors["base"] = "invalid_auth"
            else:
                try:
                    info = await validate_input(self.hass, user_input)
                except InvalidAuth:
                    errors["base"] = "invalid_auth"
                except ValueError:
                    errors["base"] = "cannot_connect"
                except Exception:  # pylint: disable=broad-exception-caught
                    _LOGGER.exception("Unexpected exception")
                    errors["base"] = "unknown"
                else:
                    return self.async_create_entry(
                        title=info["title"],
                        data=user_input,
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(DATA_SCHEMA, user_input),
            errors=errors,
            description_placeholders={"url": "https://opendata.transport.nsw.gov.au/"},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> TransportNSWOptionsFlow:
        """Get the options flow for this handler."""
        return TransportNSWOptionsFlow(config_entry)

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Return supported subentry types."""
        return {SUBENTRY_TYPE_STOP: TransportNSWSubentryFlowHandler}


class TransportNSWOptionsFlow(OptionsFlow):
    """Handle Transport NSW options."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize options flow."""
        super().__init__()
        self._config_entry = config_entry

    @property
    def config_entry(self) -> ConfigEntry:
        """Return the config entry."""
        return self._config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        errors: dict[str, str] = {}
        current_api_key = self.config_entry.data.get(CONF_API_KEY, "").strip()

        if user_input is not None:
            # A blank API key means "keep the current one"
            new_api_key = user_input.get(CONF_API_KEY, "").strip() or current_api_key
            if not is_valid_api_key(new_api_key):
                errors["base"] = "invalid_auth"
            elif new_api_key != current_api_key:
                try:
                    await validate_input(self.hass, {CONF_API_KEY: new_api_key})
                except InvalidAuth:
                    errors["base"] = "invalid_auth"
                except ValueError:
                    errors["base"] = "cannot_connect"

        if user_input is not None and not errors:
            # Check if name or API key was changed
            new_name = user_input.get(CONF_NAME, "").strip()
            current_name = self.config_entry.data.get(CONF_NAME, "").strip()

            updates = {}
            title_update = None

            if new_api_key != current_api_key:
                updates[CONF_API_KEY] = new_api_key

            if new_name != current_name:
                updates[CONF_NAME] = new_name

            # Update title if name changed or if API key changed and no custom name
            if new_name != current_name or (
                new_api_key != current_api_key and not new_name
            ):
                if new_name:
                    title_update = new_name
                else:
                    # Generate default title with API key suffix
                    api_key = (
                        new_api_key
                        if new_api_key != current_api_key
                        else current_api_key
                    )
                    api_suffix = api_key[-4:] if len(api_key) >= 4 else api_key
                    title_update = f"{DEFAULT_NAME} ({api_suffix})"

            # The API key lives only in entry data. Keep other stored options, such
            # as the legacy route and destination filters.
            options = {**self.config_entry.options, **user_input}
            options.pop(CONF_API_KEY, None)
            result = self.async_create_entry(title="", data=options)

            # Update config entry data and title if name was changed
            if updates:
                update_data = {**self.config_entry.data, **updates}
                if title_update:
                    self.hass.config_entries.async_update_entry(
                        self.config_entry, data=update_data, title=title_update
                    )
                else:
                    self.hass.config_entries.async_update_entry(
                        self.config_entry, data=update_data
                    )

            return result

        # Never send the stored API key back to the frontend
        suggested = {
            CONF_NAME: self.config_entry.data.get(CONF_NAME, DEFAULT_NAME),
            **self.config_entry.options,
            **(user_input or {}),
        }
        suggested.pop(CONF_API_KEY, None)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(OPTIONS_SCHEMA, suggested),
            errors=errors,
        )


class TransportNSWSubentryFlowHandler(ConfigSubentryFlow):
    """Handle subentry flow for adding transport stops."""

    def _generate_subentry_unique_id(
        self, parent_entry_id: str, data: dict[str, Any]
    ) -> str:
        """Generate enhanced unique ID for subentry with route/destination context."""
        stop_id = data[CONF_STOP_ID]
        route = data.get(CONF_ROUTE, "").strip()
        destination = data.get(CONF_DESTINATION, "").strip()

        parts = [parent_entry_id, stop_id]

        if route:
            parts.append(f"route_{route}")

        if destination:
            parts.append(f"dest_{destination}")

        return "_".join(parts)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Handle user step for new subentry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            user_input = {
                **user_input,
                CONF_STOP_ID: user_input[CONF_STOP_ID].strip(),
            }
            if not is_valid_stop_id(user_input[CONF_STOP_ID]):
                errors["base"] = "invalid_stop_id"

        if user_input is not None and not errors:
            # Get the parent entry to access the API key
            parent_entry = self._get_entry()
            api_key = parent_entry.data[CONF_API_KEY]

            try:
                info = await validate_subentry_input(self.hass, api_key, user_input)

                # Generate enhanced unique_id with route and destination context
                unique_id = self._generate_subentry_unique_id(
                    parent_entry.entry_id, user_input
                )

                return self.async_create_entry(
                    title=info["title"],
                    data=user_input,
                    unique_id=unique_id,
                )
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            except InvalidStop:
                errors["base"] = "stop_not_found"
            except ValueError:
                errors["base"] = "cannot_connect"
            except Exception:  # pylint: disable=broad-exception-caught
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                SUBENTRY_SCHEMA, user_input
            ),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Handle reconfiguration of existing subentry."""
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}

        if user_input is not None:
            user_input = {
                **user_input,
                CONF_STOP_ID: user_input[CONF_STOP_ID].strip(),
            }
            if not is_valid_stop_id(user_input[CONF_STOP_ID]):
                errors["base"] = "invalid_stop_id"

        if user_input is not None and not errors:
            # Get the parent entry to access the API key
            parent_entry = self._get_entry()
            api_key = parent_entry.data[CONF_API_KEY]

            try:
                info = await validate_subentry_input(self.hass, api_key, user_input)

                return self.async_update_and_abort(
                    parent_entry,
                    subentry,
                    title=info["title"],
                    data_updates=user_input,
                )
            except InvalidAuth:
                errors["base"] = "invalid_auth"
            except InvalidStop:
                errors["base"] = "stop_not_found"
            except ValueError:
                errors["base"] = "cannot_connect"
            except Exception:  # pylint: disable=broad-exception-caught
                _LOGGER.exception("Unexpected exception")
                errors["base"] = "unknown"

        # Pre-populate form with current subentry data
        current_data = dict(subentry.data)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                SUBENTRY_SCHEMA, user_input or current_data
            ),
            errors=errors,
        )
