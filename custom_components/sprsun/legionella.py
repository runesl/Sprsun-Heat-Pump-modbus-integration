"""Antilegionella settings inferred from the controller display."""

import math
import struct
from datetime import time

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.components.select import SelectEntity
from homeassistant.components.switch import SwitchEntity
from homeassistant.components.time import TimeEntity
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN

ENABLE_COIL = 109
TEMPERATURE_REGISTER = 471
WEEKDAY_REGISTER = 473
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class SprsunLegionellaBase:
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, coordinator, entry_id, model, key, domain, description):
        self.coordinator = coordinator
        self._entry_id = entry_id
        self._model = model
        self._attr_translation_key = key
        self._attr_unique_id = f"{DOMAIN}_{model}_{key}"
        self.entity_id = f"{domain}.sprsun_{model}_{key}"
        self._description = description

    async def async_added_to_hass(self):
        self.async_on_remove(self.coordinator.async_add_listener(self.async_write_ha_state))

    @property
    def available(self):
        return self.coordinator.data_coils.get(ENABLE_COIL) is True

    def _require_enabled(self):
        if not self.available:
            raise HomeAssistantError("Antilegionella is disabled or its state is unknown")

    @property
    def extra_state_attributes(self):
        return {"description": self._description}

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._entry_id)},
            "name": f"Sprsun heat pump {self._model.upper().replace('_', '-')}",
            "manufacturer": "Sprsun",
            "model": self._model.upper().replace("_", "-"),
        }


class SprsunLegionellaSwitch(SprsunLegionellaBase, SwitchEntity):
    _attr_icon = "mdi:shield-check"

    def __init__(self, coordinator, entry_id, model):
        super().__init__(
            coordinator, entry_id, model, "legionella_enable", "switch",
            "Enable or disable the controller's scheduled antilegionella function. "
            "This is an enable setting, not an indication that a cycle is running. "
            "The coil mapping was checked against the display; Modbus writing has "
            "not been verified on the heat pump.\n\n"
            "Aktiverer eller deaktiverer pumpens planlagte antilegionella-funktion. "
            "Det er en indstilling, ikke en angivelse af at en cyklus kører. "
            "Coil-mappingen er kontrolleret mod displayet; Modbus-skrivning er "
            "ikke afprøvet på varmepumpen.",
        )

    @property
    def available(self):
        return isinstance(self.coordinator.data_coils.get(ENABLE_COIL), bool)

    @property
    def is_on(self):
        return self.coordinator.data_coils.get(ENABLE_COIL)

    async def _set(self, value):
        if not self.available:
            raise HomeAssistantError("Antilegionella enable state is unknown")
        if not await self.coordinator.client.write_coil(ENABLE_COIL, value):
            raise HomeAssistantError("Failed to write antilegionella enable")
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self, **kwargs):
        await self._set(True)

    async def async_turn_off(self, **kwargs):
        await self._set(False)


class SprsunLegionellaTemperature(SprsunLegionellaBase, NumberEntity):
    _attr_icon = "mdi:thermometer"
    _attr_native_unit_of_measurement = "°C"
    _attr_native_min_value = 60.0
    _attr_native_max_value = 65.0
    _attr_native_step = 0.1
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, entry_id, model):
        super().__init__(
            coordinator, entry_id, model, "legionella_temperature", "number",
            "Antilegionella stopping temperature, not the measured water temperature. "
            "Registers 471–472 matched the display as a big-endian float; Modbus writing "
            "has not been verified. The 60–65 °C input range is provisional and is not "
            "a documented manufacturer limit. High water temperatures can cause scalding.\n\n"
            "Antilegionella-stoptemperatur, ikke den målte vandtemperatur. "
            "Register 471–472 matchede displayet som et big-endian flydende tal; "
            "Modbus-skrivning er ikke afprøvet. Inputintervallet 60–65 °C er "
            "midlertidigt og ikke en dokumenteret producentgrænse. Høje "
            "vandtemperaturer kan give skoldning.",
        )

    @property
    def native_value(self):
        words = [self.coordinator.data.get(TEMPERATURE_REGISTER + i) for i in range(2)]
        if not all(isinstance(word, int) and 0 <= word <= 65535 for word in words):
            return None
        value = struct.unpack(">f", struct.pack(">HH", *words))[0]
        return round(value, 1) if math.isfinite(value) else None

    async def async_set_native_value(self, value):
        self._require_enabled()
        if not math.isfinite(value) or not 60 <= value <= 65 or abs(value * 10 - round(value * 10)) > 1e-6:
            raise HomeAssistantError("Antilegionella temperature must be 60–65 °C in 0.1 °C steps")
        words = list(struct.unpack(">HH", struct.pack(">f", value)))
        if not await self.coordinator.client.write_registers(TEMPERATURE_REGISTER, words):
            raise HomeAssistantError("Failed to write antilegionella temperature")
        await self.coordinator.async_request_refresh()


class SprsunLegionellaWeekday(SprsunLegionellaBase, SelectEntity):
    _attr_icon = "mdi:calendar"
    _attr_options = list(WEEKDAYS)

    def __init__(self, coordinator, entry_id, model):
        super().__init__(
            coordinator, entry_id, model, "legionella_weekday", "select",
            "Weekday for the scheduled antilegionella cycle. Register 473 matched "
            "Monday and Sunday on the display; the other days and Modbus writing "
            "have not been independently verified.\n\n"
            "Ugedag for den planlagte antilegionella-cyklus. Register 473 matchede "
            "mandag og søndag på displayet; de øvrige dage og Modbus-skrivning "
            "er ikke uafhængigt afprøvet.",
        )

    @property
    def current_option(self):
        raw = self.coordinator.data.get(WEEKDAY_REGISTER)
        return WEEKDAYS[raw - 1] if isinstance(raw, int) and 1 <= raw <= 7 else None

    async def async_select_option(self, option):
        self._require_enabled()
        if option not in WEEKDAYS:
            raise HomeAssistantError("Invalid antilegionella weekday")
        if not await self.coordinator.client.write_register(WEEKDAY_REGISTER, WEEKDAYS.index(option) + 1):
            raise HomeAssistantError("Failed to write antilegionella weekday")
        await self.coordinator.async_request_refresh()


class SprsunLegionellaTime(SprsunLegionellaBase, TimeEntity):
    def __init__(self, coordinator, entry_id, model, key, register):
        super().__init__(
            coordinator, entry_id, model, key, "time",
            "Scheduled antilegionella time, inferred from adjacent hour and minute "
            "registers. The mapping and Modbus writing have not been independently "
            "verified. The controller's end-minute reading previously differed by "
            "one minute from the photograph.\n\n"
            "Tidspunkt i antilegionella-planen, udledt af tilstødende time- og "
            "minutregistre. Mappingen og Modbus-skrivning er ikke uafhængigt "
            "afprøvet. Den tidligere aflæsning af slutminuttet afveg med ét minut "
            "fra fotografiet.",
        )
        self._register = register
        self._attr_icon = "mdi:clock-outline"

    @property
    def native_value(self):
        hour = self.coordinator.data.get(self._register)
        minute = self.coordinator.data.get(self._register + 1)
        if not isinstance(hour, int) or not isinstance(minute, int):
            return None
        if not 0 <= hour <= 23 or not 0 <= minute <= 59:
            return None
        return time(hour, minute)

    async def async_set_value(self, value):
        self._require_enabled()
        if value.second or value.microsecond:
            raise HomeAssistantError("Antilegionella schedule supports minutes, not seconds")
        if not await self.coordinator.client.write_registers(self._register, [value.hour, value.minute]):
            raise HomeAssistantError("Failed to write antilegionella time")
        await self.coordinator.async_request_refresh()
