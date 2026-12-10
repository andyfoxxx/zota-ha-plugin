"""Config flow for the ZOTA Lux (ZOTA LAN) integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
)

from .api import ZotaClient, ZotaConnectionError, ZotaError
from .const import (
    CONF_BOILER_ID,
    CONF_PASSWORD,
    DEFAULT_TCP_PORT,
    DOMAIN,
)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_HOST, default="192.168.88.28"): str,
        vol.Optional(CONF_PORT, default=DEFAULT_TCP_PORT): int,
        vol.Optional(CONF_BOILER_ID): str,
        vol.Optional(CONF_PASSWORD): str,
    }
)


class ZotaLuxConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ZOTA Lux."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step: connection parameters of the ZOTA LAN module."""
        errors: dict[str, str] = {}

        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = user_input.get(CONF_PORT, DEFAULT_TCP_PORT)
            boiler_id = user_input.get(CONF_BOILER_ID, "").strip()
            password = user_input.get(CONF_PASSWORD, "").strip()

            client = ZotaClient(
                host, port, boiler_id=boiler_id, password=password or ""
            )
            try:
                await client.connect()
                state = await client.update()
            except ZotaConnectionError:
                errors["base"] = "cannot_connect"
            except ZotaError:
                errors["base"] = "protocol_error"
            except Exception:  # noqa: BLE001
                errors["base"] = "unknown"
            else:
                unique_id = boiler_id or f"{host}:{port}"
                await self.async_set_unique_id(unique_id)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=state.info.name or f"ZOTA Lux ({host})",
                    data={
                        CONF_HOST: host,
                        CONF_PORT: port,
                        CONF_BOILER_ID: boiler_id,
                        CONF_PASSWORD: password,
                    },
                )
            finally:
                await client.close()

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):  # noqa: ANN001, ANN205
        """Create the options flow (PID-регулятор)."""
        return ZotaLuxOptionsFlow()


class ZotaLuxOptionsFlow(OptionsFlow):
    """Настройки PID-регулятора."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        from . import (
            OPT_PID_KD,
            OPT_PID_KI,
            OPT_PID_KP,
            OPT_PID_MIN_HOLD,
            OPT_PID_SENSOR,
            OPT_PID_SETPOINT,
            DOMAIN as D,
        )

        errors: dict[str, str] = {}
        if user_input is not None:
            options = {
                **self.config_entry.options,
                OPT_PID_SENSOR: user_input[OPT_PID_SENSOR],
                OPT_PID_SETPOINT: user_input[OPT_PID_SETPOINT],
                OPT_PID_KP: user_input[OPT_PID_KP],
                OPT_PID_KI: user_input[OPT_PID_KI],
                OPT_PID_KD: user_input[OPT_PID_KD],
                OPT_PID_MIN_HOLD: user_input[OPT_PID_MIN_HOLD],
            }
            self.hass.config_entries.async_update_entry(
                self.config_entry, options=options
            )
            # применяем на лету, без перезагрузки
            data = self.hass.data.get(D, {}).get(self.config_entry.entry_id)
            if data is not None:
                data.regulator.apply_pid_options(options)
            return self.async_create_entry(title="", data={})

        opts = self.config_entry.options
        sensor_default = opts.get(OPT_PID_SENSOR) or None
        sensor_key = (
            vol.Required(OPT_PID_SENSOR, default=sensor_default)
            if sensor_default
            else vol.Required(OPT_PID_SENSOR)
        )
        schema = vol.Schema(
            {
                sensor_key: EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="temperature")
                ),
                vol.Required(
                    OPT_PID_SETPOINT, default=opts.get(OPT_PID_SETPOINT, 22.0)
                ): NumberSelector(
                    NumberSelectorConfig(min=5, max=35, step=0.5, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    OPT_PID_KP, default=opts.get(OPT_PID_KP, 1.0)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=10, step=0.1, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    OPT_PID_KI, default=opts.get(OPT_PID_KI, 0.0008)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=1, step=0.0001, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    OPT_PID_KD, default=opts.get(OPT_PID_KD, 30.0)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=300, step=1, mode=NumberSelectorMode.BOX)
                ),
                vol.Required(
                    OPT_PID_MIN_HOLD, default=opts.get(OPT_PID_MIN_HOLD, 120)
                ): NumberSelector(
                    NumberSelectorConfig(min=0, max=3600, step=10, mode=NumberSelectorMode.BOX)
                ),
            }
        )
        return self.async_show_form(
            step_id="init", data_schema=schema, errors=errors
        )
