import logging
import math

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import slugify
from homeassistant.config_entries import ConfigEntry

from .const import DOMAIN
from .coordinator import SprsunCoordinator
from .legionella import SprsunLegionellaTemperature

# Import definicji numberów per model
from .models.CGK050V3L.numbers import ENTITIES as NUMBERS_050

_LOGGER = logging.getLogger(__name__)

MODEL_NUMBERS_MAP = {
    "cgk_050v3l": NUMBERS_050,
}


# ---------------------------------------------------------
# SETUP ENTRY
# ---------------------------------------------------------


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
):
    """Register number entities for the model."""
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator: SprsunCoordinator = data["coordinator"]
    model: str = data["model"]

    numbers_def = MODEL_NUMBERS_MAP.get(model, [])
    entities = [
        SprsunNumberEntity(coordinator, entry.entry_id, model, definition)
        for definition in numbers_def
    ]
    if model.lower() == "cgk_050v3l":
        entities.append(SprsunLegionellaTemperature(coordinator, entry.entry_id, model))

    async_add_entities(entities)


# ---------------------------------------------------------
# NUMBER MODBUS
# ---------------------------------------------------------


class SprsunNumberEntity(NumberEntity):
    """Number entity based on coordinator and Modbus registers."""

    _attr_should_poll = False

    def __init__(
        self,
        coordinator: SprsunCoordinator,
        entry_id: str,
        model: str,
        definition: dict,
    ) -> None:
        self.coordinator = coordinator
        self._entry_id = entry_id
        self._model = model
        self._def = definition

        self._register = definition["register"]
        self._word_count = definition.get("word_count", 1)

        if translation_key := definition.get("translation_key"):
            self._attr_has_entity_name = True
            self._attr_translation_key = translation_key
        else:
            self._attr_name = definition["name"]
        self._attr_unique_id = f"{DOMAIN}_{model}_number_{self._register}"

        slug = slugify(f"sprsun_{model}_{definition.get('id', definition['name'])}")

        self.entity_id = f"number.{slug}"
        self._scale = definition.get("scale", 1.0)
        self._signed = definition.get("signed", False)
        self._attr_native_min_value = definition["min"] * self._scale
        self._attr_native_max_value = definition["max"] * self._scale
        self._attr_native_step = definition["step"] * self._scale
        self._attr_icon = definition.get("icon")
        self._attr_native_unit_of_measurement = definition.get("unit")

        mode = definition.get("mode", "slider")
        self._attr_mode = NumberMode.BOX if mode == "box" else NumberMode.SLIDER

        self._attr_available = True

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            self.coordinator.async_add_listener(self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        enabled_coil = self._def.get("enabled_coil")
        return self._attr_available and (
            enabled_coil is None
            or self.coordinator.data_coils.get(enabled_coil) is True
        ) and (
            "available_modes" not in self._def
            or self.coordinator.data.get(self._def["mode_register"])
            in self._def["available_modes"]
        )

    @property
    def native_value(self):
        val = self.coordinator.data.get(self._register)
        if val is not None:
            if self._word_count == 2:
                low_word = self.coordinator.data.get(self._register + 1)
                if low_word is None:
                    return None
                val = (val << 16) | low_word
            if self._signed and val > 32767:
                val -= 65536
            return val * self._scale
        return None

    @property
    def extra_state_attributes(self):
        description = self._def.get("description")
        return {"description": description} if description else None

    async def async_set_native_value(self, value: float) -> None:
        if self._def.get("require_ack"):
            if not self.available:
                raise HomeAssistantError("Setting is not available")
            if (
                not math.isfinite(value)
                or not self._attr_native_min_value <= value <= self._attr_native_max_value
            ):
                raise HomeAssistantError("Value outside the allowed range")
            raw_value = round(value / self._scale)
            if (
                not math.isclose(value, raw_value * self._scale, rel_tol=0, abs_tol=1e-8)
                or (raw_value - self._def["min"]) % self._def["step"]
            ):
                raise HomeAssistantError("Value does not match the allowed step")
            if self._word_count == 2:
                success = await self.coordinator.client.write_registers(
                    self._register, [raw_value >> 16, raw_value & 0xFFFF]
                )
            else:
                success = await self.coordinator.client.write_register(self._register, raw_value)
            if not success:
                raise HomeAssistantError(f"Failed to write register {self._register}")
            await self.coordinator.async_request_refresh()
            return

        try:
            raw_value = round(value / self._scale)
            if self._signed:
                raw_value &= 0xFFFF
            await self.coordinator.client.write_register(self._register, raw_value)
            await self.coordinator.async_request_refresh()
        except Exception as err:  # pylint: disable=broad-except
            _LOGGER.error("Error writing number %s: %s", self._attr_name, err)

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._entry_id)},
            "name": f"Pompa ciepła Sprsun {self._model.upper().replace('_', '-')}",
            "manufacturer": "Sprsun",
            "model": self._model.upper().replace("_", "-"),
        }
