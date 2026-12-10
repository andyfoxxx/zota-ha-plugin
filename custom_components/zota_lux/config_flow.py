"""Config flow for the ZOTA Lux (ZOTA LAN) integration."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_HOST, CONF_PORT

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
