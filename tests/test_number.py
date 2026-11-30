"""Tests for number entities without a Home Assistant runtime."""

import ast
import logging
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock


class NumberEntityTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        source = (
            Path(__file__).resolve().parents[1]
            / "custom_components/sprsun/number.py"
        )
        tree = ast.parse(source.read_text())
        entity_class = next(
            node for node in tree.body
            if isinstance(node, ast.ClassDef) and node.name == "SprsunNumberEntity"
        )
        namespace = {
            "NumberEntity": object,
            "SprsunCoordinator": object,
            "DOMAIN": "sprsun",
            "slugify": lambda value: value,
            "NumberMode": SimpleNamespace(BOX="box", SLIDER="slider"),
            "_LOGGER": logging.getLogger(__name__),
        }
        exec(
            compile(
                ast.Module(body=[entity_class], type_ignores=[]), str(source), "exec"
            ),
            namespace,
        )
        cls.entity_class = namespace["SprsunNumberEntity"]
        model = source.parent / "models/CGK050V3L/numbers.py"
        namespace = {}
        exec(compile(ast.parse(model.read_text()), str(model), "exec"), namespace)
        cls.all_definitions = namespace["ENTITIES"]
        cls.definitions = {
            definition["register"]: definition for definition in namespace["ENTITIES"]
        }

    def make_entity(self, register, raw):
        coordinator = SimpleNamespace(
            data={register: raw},
            client=SimpleNamespace(write_register=AsyncMock(return_value=True)),
            async_request_refresh=AsyncMock(),
        )
        return self.entity_class(
            coordinator, "test-entry", "cgk_050v3l", self.definitions[register]
        )

    def test_description_is_exposed_as_state_attribute(self):
        entity = self.entity_class.__new__(self.entity_class)
        description = "Explanation.\n\nSource: manual, p. 5."
        entity._def = {"description": description}
        self.assertEqual(entity.extra_state_attributes, {"description": description})

    def test_numbers_without_descriptions_have_no_extra_attributes(self):
        entity = self.entity_class.__new__(self.entity_class)
        entity._def = {"register": 81}
        self.assertIsNone(entity.extra_state_attributes)

    def test_defrost_temperatures_decode_sign_and_scale(self):
        for register, raw, expected in (
            (83, 65526, -1.0),
            (83, 65336, -20.0),
            (84, 150, 15.0),
            (85, 65236, -30.0),
            (85, 150, 15.0),
            (86, 70, 7.0),
        ):
            with self.subTest(register=register, raw=raw):
                entity = self.make_entity(register, raw)
                self.assertAlmostEqual(entity.native_value, expected)

    def test_scaled_temperature_input_ranges(self):
        for register, minimum, maximum in (
            (83, -20, 30),
            (84, 0, 30),
            (85, -30, 30),
            (86, 1, 30),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, 0)
                self.assertEqual(entity._attr_native_min_value, minimum)
                self.assertEqual(entity._attr_native_max_value, maximum)
                self.assertEqual(entity._attr_native_step, 0.1)

    def test_defrost_temperature_profiles_decode_dump_values(self):
        for register, raw, expected, minimum, maximum in (
            (480, 50, 5.0, 1, 30),
            (481, 60, 6.0, 1, 30),
            (482, 75, 75, 0, 999),
            (483, 65, 65, 0, 999),
            (484, 240, 240, 0, 999),
            (485, 10, 10, 0, 999),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertEqual(entity.native_value, expected)
                self.assertEqual(entity._attr_native_min_value, minimum)
                self.assertEqual(entity._attr_native_max_value, maximum)

    def test_defrost_timing_and_pressure_mappings_decode_dump_values(self):
        for register, raw, expected in (
            (92, 11, 11),
            (93, 12, 12),
            (94, 13, 13),
            (95, 350, 35.0),
            (96, 20, 2.0),
            (97, 250, 25.0),
            (98, 70, 7.0),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertEqual(entity.native_value, expected)

    def test_user_mode_settings_decode_and_cover_each_temperature_interval(self):
        registers = [definition["register"] for definition in self.all_definitions]
        self.assertEqual(len(registers), len(set(registers)))
        for base in range(112, 162, 5):
            for offset, raw, expected, unit in (
                (0, 40, 4.0, "K"),
                (1, 350, 35.0, "K"),
                (2, 75, 75, "%"),
                (3, 355, 355, "steps"),
            ):
                with self.subTest(register=base + offset):
                    entity = self.make_entity(base + offset, raw)
                    self.assertEqual(entity.native_value, expected)
                    self.assertEqual(entity._attr_native_unit_of_measurement, unit)

    def test_eco_and_night_speed_settings_decode_display_values(self):
        for register, raw, expected in (
            (263, 449, 44.9),
            (264, 5000, 500),
            (265, 353, 35.3),
            (266, 315, 31.5),
            (267, 212, 21.2),
            (268, 361, 36.1),
            (269, 345, 34.5),
            (270, 345, 34.5),
            (271, 349, 34.9),
            (272, 345, 34.5),
            (273, 349, 34.9),
            (274, 342, 34.2),
            (275, 361, 36.1),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertAlmostEqual(entity.native_value, expected)
                self.assertEqual(entity._attr_native_unit_of_measurement, "rps")
        fan = self.make_entity(264, 5000)
        self.assertEqual(fan._attr_native_max_value, 1000)
        self.assertEqual(fan._attr_native_step, 1)

    async def test_user_mode_compressor_speeds_decode_and_encode(self):
        for register, raw in (
            (116, 327),
            (121, 293),
            (126, 349),
            (131, 412),
            (136, 424),
            (141, 431),
            (146, 448),
            (151, 520),
            (156, 307),
            (161, 295),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertAlmostEqual(entity.native_value, raw / 10)
                self.assertEqual(entity._attr_native_unit_of_measurement, "rps")
                self.assertEqual(entity._attr_native_min_value, 20)
                self.assertEqual(entity._attr_native_max_value, 70)
                self.assertEqual(entity._attr_native_step, 0.1)
                await entity.async_set_native_value(raw / 10)
                entity.coordinator.client.write_register.assert_awaited_once_with(
                    register, raw
                )

    async def test_defrost_pump_speed_is_scaled_in_percent(self):
        entity = self.make_entity(82, 800)
        self.assertEqual(entity.native_value, 80)
        self.assertEqual(entity._attr_native_unit_of_measurement, "%")
        self.assertEqual(entity._attr_native_min_value, 0)
        self.assertEqual(entity._attr_native_max_value, 100)
        self.assertEqual(entity._attr_native_step, 0.1)
        await entity.async_set_native_value(80.5)
        entity.coordinator.client.write_register.assert_awaited_once_with(82, 805)

    async def test_cooling_minimum_and_heating_maximum_are_signed_temperatures(self):
        for register, raw, expected, name in (
            (72, 120, 12, "Minimum køleindstilling"),
            (73, 550, 55, "Maksimal varmeindstilling"),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertEqual(entity.native_value, expected)
                self.assertEqual(entity._attr_name, name)
                self.assertEqual(entity._attr_native_unit_of_measurement, "°C")
                self.assertEqual(entity._attr_native_min_value, -99)
                self.assertEqual(entity._attr_native_max_value, 100)
                self.assertEqual(entity._attr_native_step, 0.1)
                await entity.async_set_native_value(-5.3)
                entity.coordinator.client.write_register.assert_awaited_once_with(
                    register, 65483
                )

    async def test_eco_and_night_speed_writes_are_scaled(self):
        for register, value, raw in (
            (263, 44.9, 449),
            (264, 500, 5000),
            (267, 21.2, 212),
            (274, 34.2, 342),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, 0)
                await entity.async_set_native_value(value)
                entity.coordinator.client.write_register.assert_awaited_once_with(
                    register, raw
                )

    async def test_temperature_writes_encode_sign_and_round_decimals(self):
        for register, value, expected_raw in (
            (83, -1.0, 65526),
            (83, -0.3, 65533),
            (84, 0.3, 3),
            (85, -30.0, 65236),
            (85, 15.0, 150),
            (86, 7.3, 73),
        ):
            with self.subTest(register=register, value=value):
                entity = self.make_entity(register, 0)
                await entity.async_set_native_value(value)
                entity.coordinator.client.write_register.assert_awaited_once_with(
                    register, expected_raw
                )
                entity.coordinator.async_request_refresh.assert_awaited_once()

    async def test_other_register_conversions_are_preserved(self):
        for register, raw, value in ((13, 50, 50), (81, 650, 65)):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertEqual(entity.native_value, value)
                await entity.async_set_native_value(value)
                entity.coordinator.client.write_register.assert_awaited_once_with(
                    register, raw
                )

    async def test_user_mode_settings_encode_values(self):
        for register, value, raw in (
            (112, 4.3, 43),
            (113, 35.2, 352),
            (114, 75, 75),
            (115, 355, 355),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, 0)
                await entity.async_set_native_value(value)
                entity.coordinator.client.write_register.assert_awaited_once_with(
                    register, raw
                )
