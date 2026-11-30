"""Time settings for the heat pump."""

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .legionella import SprsunLegionellaTime


async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    model = data["model"]
    if model.lower() == "cgk_050v3l":
        coordinator = data["coordinator"]
        async_add_entities([
            SprsunClockTime(coordinator, entry.entry_id, model),
            SprsunLegionellaTime(coordinator, entry.entry_id, model, "legionella_start", 474),
            SprsunLegionellaTime(coordinator, entry.entry_id, model, "legionella_end", 476),
        ])


class SprsunClockTime(TimeEntity):
    """Set the controller's clock to minute precision."""

    _attr_has_entity_name = True
    _attr_translation_key = "clock_time"
    _attr_icon = "mdi:clock-outline"
    _attr_should_poll = False

    def __init__(self, coordinator, entry_id, model):
        self.coordinator = coordinator
        self._entry_id = entry_id
        self._model = model
        self._attr_unique_id = f"{DOMAIN}_{model}_clock_time"
        self.entity_id = f"time.sprsun_{model}_clock_time"

    async def async_added_to_hass(self):
        self.async_on_remove(
            self.coordinator.async_add_listener(self.async_write_ha_state)
        )

    @property
    def native_value(self) -> time | None:
        hour = self.coordinator.data.get(185)
        minute = self.coordinator.data.get(186)
        if not isinstance(hour, int) or not isinstance(minute, int):
            return None
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            return None
        return time(hour, minute)

    async def async_set_value(self, value: time) -> None:
        if value.second or value.microsecond:
            raise HomeAssistantError("The heat pump clock supports minutes, not seconds")
        if not await self.coordinator.client.write_registers(185, [value.hour, value.minute]):
            raise HomeAssistantError("Failed to write the heat pump clock")
        await self.coordinator.async_request_refresh()

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._entry_id)},
            "name": f"Sprsun heat pump {self._model.upper().replace('_', '-')}",
            "manufacturer": "Sprsun",
            "model": self._model.upper().replace("_", "-"),
        }
