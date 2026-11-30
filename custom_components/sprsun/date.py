"""Date settings for the heat pump."""

from datetime import date

from homeassistant.components.date import DateEntity
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    data = hass.data[DOMAIN][entry.entry_id]
    model = data["model"]
    if model.lower() == "cgk_050v3l":
        async_add_entities([SprsunClockDate(data["coordinator"], entry.entry_id, model)])


class SprsunClockDate(DateEntity):
    """Set the controller's date."""

    _attr_has_entity_name = True
    _attr_translation_key = "clock_date"
    _attr_icon = "mdi:calendar"
    _attr_should_poll = False

    def __init__(self, coordinator, entry_id, model):
        self.coordinator = coordinator
        self._entry_id = entry_id
        self._model = model
        self._attr_unique_id = f"{DOMAIN}_{model}_clock_date"
        self.entity_id = f"date.sprsun_{model}_clock_date"

    async def async_added_to_hass(self):
        self.async_on_remove(
            self.coordinator.async_add_listener(self.async_write_ha_state)
        )

    @property
    def native_value(self) -> date | None:
        year = self.coordinator.data.get(182)
        month = self.coordinator.data.get(183)
        day = self.coordinator.data.get(184)
        if not all(isinstance(value, int) for value in (year, month, day)):
            return None
        if not 0 <= year <= 99:
            return None
        try:
            return date(2000 + year, month, day)
        except ValueError:
            return None

    async def async_set_value(self, value: date) -> None:
        if not 2000 <= value.year <= 2099:
            raise HomeAssistantError("The heat pump supports dates from 2000 to 2099")
        if not await self.coordinator.client.write_registers(
            182, [value.year - 2000, value.month, value.day]
        ):
            raise HomeAssistantError("Failed to write the heat pump date")
        await self.coordinator.async_request_refresh()

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._entry_id)},
            "name": f"Sprsun heat pump {self._model.upper().replace('_', '-')}",
            "manufacturer": "Sprsun",
            "model": self._model.upper().replace("_", "-"),
        }
