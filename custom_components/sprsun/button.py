import logging
from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import slugify
from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import HomeAssistantError

from .const import DOMAIN
from .coordinator import SprsunCoordinator

# Importy buttonów dla wszystkich modeli
from .models.CGK050V3L.buttons import ENTITIES as BUTTONS_050

_LOGGER = logging.getLogger(__name__)

MODEL_BUTTONS_MAP = {
    "cgk_050v3l": BUTTONS_050,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
):
    """Register buttons for the model."""
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator: SprsunCoordinator = data["coordinator"]
    model: str = data["model"]

    buttons_def = MODEL_BUTTONS_MAP.get(model, [])
    entities = [
        SprsunGenericButton(coordinator, entry.entry_id, model, definition)
        for definition in buttons_def
    ]

    async_add_entities(entities)


class SprsunGenericButton(ButtonEntity):
    """Button that writes to a Modbus register or coil."""

    _attr_should_poll = False

    def __init__(self, coordinator: SprsunCoordinator, entry_id, model, definition):
        self.coordinator = coordinator
        self._entry_id = entry_id
        self._model = model
        self._def = definition

        self._register = definition["register"]

        self._attr_name = definition["name"]
        self._attr_unique_id = f"{DOMAIN}_{model}_button_{self._register}"
        self._attr_icon = definition.get("icon", "mdi:gesture-tap-button")

        slug = slugify(f"sprsun_{model}_{definition['name']}")
        self.entity_id = f"button.{slug}"

        self._attr_available = True

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self._entry_id)},
            "name": f"Sprsun heat pump {self._model.upper().replace('_', '-')}",
            "manufacturer": "Sprsun",
            "model": self._model.upper().replace('_', '-'),
        }

    async def async_press(self) -> None:
        """Write the button's activation value."""
        write_type = self._def.get("write_type", "register")
        try:
            if write_type == "coil":
                success = await self.coordinator.client.write_coil(self._register, True)
            else:
                success = await self.coordinator.client.write_register(self._register, 1)
        except Exception as err:
            raise HomeAssistantError(f"Failed to activate {self._attr_name}") from err
        if not success:
            raise HomeAssistantError(f"Failed to activate {self._attr_name}")
        _LOGGER.info("BUTTON %s: wrote to %s %s", self._attr_name, write_type, self._register)
