"""Config flow for the Junkers EMS integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_HOST,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.util.unit_conversion import EnergyConverter
import voluptuous as vol

from .api import (
    EmsEspAuthError,
    EmsEspClient,
    EmsEspConnectionError,
    EmsEspError,
    normalize_host,
)
from .const import (
    CONF_ALLOW_WRITE,
    CONF_CALORIFIC_VALUE,
    CONF_GAS_METER,
    CONF_GAS_METER_UNIT,
    CONF_HEAT_PUMP_HEAT,
    CONF_MIN_LOCK_TIME,
    CONF_MIN_RUNTIME,
    DEFAULT_MIN_LOCK_TIME,
    DEFAULT_MIN_RUNTIME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    GAS_UNIT_KWH,
    GAS_UNIT_M3,
    MAX_MIN_TIME,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .coordinator import JunkersEmsConfigEntry
from .parsing import get_path, parse_bool, parse_hostname

_LOGGER = logging.getLogger(__name__)

_TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_INTERVAL_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=MIN_SCAN_INTERVAL,
        max=MAX_SCAN_INTERVAL,
        step=1,
        unit_of_measurement=UnitOfTime.SECONDS,
        mode=NumberSelectorMode.BOX,
    )
)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): TextSelector(),
        vol.Optional(CONF_TOKEN): _TOKEN_SELECTOR,
        vol.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): (
            _INTERVAL_SELECTOR
        ),
        vol.Required(CONF_ALLOW_WRITE, default=False): BooleanSelector(),
    }
)

RECONFIGURE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST): TextSelector(),
        vol.Optional(CONF_TOKEN): _TOKEN_SELECTOR,
        vol.Required(CONF_ALLOW_WRITE, default=False): BooleanSelector(),
    }
)

REAUTH_SCHEMA = vol.Schema({vol.Required(CONF_TOKEN): _TOKEN_SELECTOR})

OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SCAN_INTERVAL, default=DEFAULT_SCAN_INTERVAL): (
            _INTERVAL_SELECTOR
        ),
        vol.Optional(CONF_GAS_METER): EntitySelector(
            EntitySelectorConfig(domain="sensor")
        ),
        vol.Required(CONF_GAS_METER_UNIT, default=GAS_UNIT_M3): SelectSelector(
            SelectSelectorConfig(
                options=[GAS_UNIT_M3, GAS_UNIT_KWH],
                translation_key=CONF_GAS_METER_UNIT,
                mode=SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(CONF_CALORIFIC_VALUE): NumberSelector(
            NumberSelectorConfig(
                min=5,
                max=15,
                step=0.001,
                unit_of_measurement="kWh/m³",
                mode=NumberSelectorMode.BOX,
            )
        ),
        vol.Optional(CONF_HEAT_PUMP_HEAT): EntitySelector(
            EntitySelectorConfig(domain="sensor", device_class="energy")
        ),
    }
)

_MINUTES_SELECTOR = NumberSelector(
    NumberSelectorConfig(
        min=0,
        max=MAX_MIN_TIME,
        step=1,
        unit_of_measurement=UnitOfTime.MINUTES,
        mode=NumberSelectorMode.BOX,
    )
)

# Only shown while write access is allowed
CONTROL_OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_MIN_RUNTIME, default=DEFAULT_MIN_RUNTIME): _MINUTES_SELECTOR,
        vol.Required(
            CONF_MIN_LOCK_TIME, default=DEFAULT_MIN_LOCK_TIME
        ): _MINUTES_SELECTOR,
    }
)

_VOLUME_UNITS = {str(unit) for unit in UnitOfVolume}


def _token_missing(
    system: Mapping[str, Any], allow_write: bool, token: str | None
) -> bool:
    """Return True if writing was asked for but the gateway needs a token."""
    if not allow_write or token:
        return False
    return parse_bool(get_path(system, "settings.noTokenApi")) is not True


def _gateway_hostname(system: Mapping[str, Any]) -> str | None:
    """Return the host name the gateway reports about itself."""
    return parse_hostname(get_path(system, "network.hostname"))


class JunkersEmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the setup of an EMS-ESP gateway."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._discovered_host: str | None = None
        self._discovered_name: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: JunkersEmsConfigEntry,
    ) -> JunkersEmsOptionsFlow:
        """Return the options flow."""
        return JunkersEmsOptionsFlow()

    async def _async_probe(
        self, host: str, token: str | None
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Read ``/api/system``. Returns the data or an error key."""
        client = EmsEspClient(async_get_clientsession(self.hass), host, token)
        try:
            return await client.async_get_system(), None
        except EmsEspAuthError:
            return None, "invalid_auth"
        except EmsEspConnectionError:
            return None, "cannot_connect"
        except EmsEspError:
            return None, "not_ems_esp"
        except Exception:
            _LOGGER.exception("Unexpected error while probing %s", host)
            return None, "unknown"

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for address, token, interval and write permission."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = normalize_host(user_input[CONF_HOST])
            token = user_input.get(CONF_TOKEN) or None
            system, error = await self._async_probe(host, token)
            if error or system is None:
                errors["base"] = error or "unknown"
            elif _token_missing(system, user_input[CONF_ALLOW_WRITE], token):
                errors[CONF_TOKEN] = "token_required"
            else:
                if hostname := _gateway_hostname(system):
                    await self.async_set_unique_id(hostname, raise_on_progress=False)
                    self._abort_if_unique_id_configured()
                self._async_abort_entries_match({CONF_HOST: host})
                data: dict[str, Any] = {
                    CONF_HOST: host,
                    CONF_ALLOW_WRITE: user_input[CONF_ALLOW_WRITE],
                }
                if token:
                    data[CONF_TOKEN] = token
                return self.async_create_entry(
                    title=f"Junkers EMS ({host})",
                    data=data,
                    options={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])},
                )

        suggested = user_input or {CONF_HOST: self._discovered_host or ""}
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, suggested),
            errors=errors,
        )

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle a gateway announced via mDNS."""
        host = str(discovery_info.ip_address)
        announced = parse_hostname(
            discovery_info.hostname.rstrip(".").removesuffix(".local")
        )

        system, error = await self._async_probe(host, None)
        if error and error != "invalid_auth":
            return self.async_abort(reason="not_ems_esp")
        name = (_gateway_hostname(system) if system else None) or announced
        if name is None:
            return self.async_abort(reason="not_ems_esp")

        # What a device says about itself cannot be verified. A second device
        # with the same name therefore gets its own entry in the list instead
        # of pushing the first one aside: the address tells them apart.
        await self.async_set_unique_id(name, raise_on_progress=False)
        self._abort_if_unique_id_configured()
        for candidate in (host, name, f"{name}.local"):
            self._async_abort_entries_match({CONF_HOST: candidate})
        placeholders = {"name": f"{name} ({host})"}
        for flow in self._async_in_progress(include_uninitialized=True):
            context = flow["context"]
            if (
                context.get("unique_id") == name
                and context.get("title_placeholders") == placeholders
            ):
                return self.async_abort(reason="already_in_progress")

        self._discovered_host = host
        self._discovered_name = name
        self.context["title_placeholders"] = placeholders
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the admin check the announced address before anything is entered."""
        if user_input is not None:
            return await self.async_step_user()
        self._set_confirm_only()
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={
                "name": self._discovered_name or "",
                "host": self._discovered_host or "",
            },
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start again after the gateway rejected the access."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            _, error = await self._async_probe(
                entry.data[CONF_HOST], user_input[CONF_TOKEN]
            )
            if error:
                errors["base"] = error
            else:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_TOKEN: user_input[CONF_TOKEN]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            errors=errors,
            description_placeholders={"host": entry.data[CONF_HOST]},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change address, token or write permission."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = normalize_host(user_input[CONF_HOST])
            token = user_input.get(CONF_TOKEN) or None
            system, error = await self._async_probe(host, token)
            if error or system is None:
                errors["base"] = error or "unknown"
            elif _token_missing(system, user_input[CONF_ALLOW_WRITE], token):
                errors[CONF_TOKEN] = "token_required"
            else:
                unique_id = _gateway_hostname(system) or entry.unique_id
                for other in self._async_current_entries(include_ignore=False):
                    if other.entry_id != entry.entry_id and (
                        other.data.get(CONF_HOST) == host
                        or (unique_id and other.unique_id == unique_id)
                    ):
                        return self.async_abort(reason="already_configured")
                data: dict[str, Any] = {
                    CONF_HOST: host,
                    CONF_ALLOW_WRITE: user_input[CONF_ALLOW_WRITE],
                }
                if token:
                    data[CONF_TOKEN] = token
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=unique_id,
                    title=f"Junkers EMS ({host})",
                    data=data,
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                RECONFIGURE_SCHEMA, user_input or entry.data
            ),
            errors=errors,
        )


class JunkersEmsOptionsFlow(OptionsFlowWithReload):
    """Polling interval, the optional meters and the minimum times."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the options."""
        # The minimum times only matter (and only show) with write access.
        allow_write = bool(self.config_entry.data.get(CONF_ALLOW_WRITE, False))
        schema = (
            OPTIONS_SCHEMA.extend(CONTROL_OPTIONS_SCHEMA.schema)
            if allow_write
            else OPTIONS_SCHEMA
        )
        errors: dict[str, str] = {}
        if user_input is not None:
            options: dict[str, Any] = {
                CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                CONF_GAS_METER_UNIT: user_input[CONF_GAS_METER_UNIT],
            }
            for key in (CONF_MIN_RUNTIME, CONF_MIN_LOCK_TIME):
                # Keep the stored times while they are not shown.
                if key in user_input:
                    options[key] = int(user_input[key])
                elif key in self.config_entry.options:
                    options[key] = self.config_entry.options[key]
            for key in (CONF_GAS_METER, CONF_CALORIFIC_VALUE, CONF_HEAT_PUMP_HEAT):
                if user_input.get(key):
                    options[key] = user_input[key]
            if self._unit_mismatch(options):
                errors[CONF_GAS_METER_UNIT] = "unit_mismatch"
            else:
                return self.async_create_entry(data=options)

        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.config_entry.options
            ),
            errors=errors,
        )

    def _unit_mismatch(self, options: Mapping[str, Any]) -> bool:
        """Return True if the gas meter clearly counts in the other unit."""
        entity_id = options.get(CONF_GAS_METER)
        if not entity_id or (state := self.hass.states.get(entity_id)) is None:
            return False
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
        if options[CONF_GAS_METER_UNIT] == GAS_UNIT_M3:
            return unit in EnergyConverter.VALID_UNITS
        return unit in _VOLUME_UNITS
