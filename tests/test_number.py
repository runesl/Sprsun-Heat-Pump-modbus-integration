"""Tests for number entities without a Home Assistant runtime."""

import ast
import json
import logging
import math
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
            "HomeAssistantError": RuntimeError,
            "math": math,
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
            client=SimpleNamespace(
                write_register=AsyncMock(return_value=True),
                write_registers=AsyncMock(return_value=True),
            ),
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

    async def test_hot_water_setpoint_scales_reads_and_writes(self):
        entity = self.make_entity(3, 450)
        self.assertEqual(entity.native_value, 45.0)
        self.assertEqual(entity._attr_native_unit_of_measurement, "°C")
        self.assertEqual(entity._attr_native_min_value, 30.0)
        self.assertEqual(entity._attr_native_max_value, 55.0)
        self.assertAlmostEqual(entity._attr_native_step, 0.1)
        await entity.async_set_native_value(45.5)
        entity.coordinator.client.write_register.assert_awaited_once_with(3, 455)

    async def test_pressure_offsets_use_tenths_of_a_bar(self):
        root = Path(__file__).resolve().parents[1] / "custom_components/sprsun"
        for register, key in (
            (305, "compression_sensor_offset"),
            (306, "suction_pressure_sensor_offset"),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, 20)
                self.assertAlmostEqual(entity.native_value, 2.0)
                self.assertEqual(entity._attr_native_unit_of_measurement, "bar")
                self.assertEqual(entity._attr_native_min_value, 0)
                self.assertAlmostEqual(entity._attr_native_max_value, 9.9)
                self.assertAlmostEqual(entity._attr_native_step, 0.1)
                self.assertEqual(entity._attr_translation_key, key)
                self.assertIn("Positiv", entity.extra_state_attributes["description"])
                await entity.async_set_native_value(0.3)
                entity.coordinator.client.write_register.assert_awaited_once_with(register, 3)
                with self.assertRaises(RuntimeError):
                    await entity.async_set_native_value(-0.1)
                for filename in ("strings.json", "translations/en.json", "translations/da.json"):
                    translations = json.loads((root / filename).read_text())["entity"]["number"]
                    self.assertTrue(translations[key]["name"])

    async def test_temperature_sensor_offsets_use_tenths_of_a_degree(self):
        root = Path(__file__).resolve().parents[1] / "custom_components/sprsun"
        danish = json.loads((root / "translations/da.json").read_text())["entity"]["number"]
        for register in (300, 301, 302, 303, 304, 307, 308):
            with self.subTest(register=register):
                entity = self.make_entity(register, 20)
                self.assertAlmostEqual(entity.native_value, 2.0)
                self.assertEqual(entity._attr_native_unit_of_measurement, "°C")
                self.assertAlmostEqual(entity._attr_native_step, 0.1)
                self.assertAlmostEqual(entity._attr_native_max_value, 9.9)
                self.assertTrue(danish[entity._attr_translation_key]["name"].startswith("Offset "))
                await entity.async_set_native_value(2.1)
                entity.coordinator.client.write_register.assert_awaited_once_with(register, 21)

    async def test_address_reads_and_writes_two_big_endian_words(self):
        entity = self.make_entity(74, 0)
        self.assertIsNone(entity.native_value)
        entity.coordinator.data[75] = 1
        self.assertEqual(entity.native_value, 1)
        await entity.async_set_native_value(2)
        entity.coordinator.client.write_registers.assert_awaited_once_with(74, [0, 2])
        entity.coordinator.client.write_register.assert_not_awaited()
        entity.coordinator.async_request_refresh.assert_awaited_once()
        with self.assertRaises(RuntimeError):
            await entity.async_set_native_value(0)
        entity.coordinator.client.write_registers.return_value = False
        with self.assertRaises(RuntimeError):
            await entity.async_set_native_value(2)

    async def test_oil_recovery_settings_read_write_and_translate(self):
        root = Path(__file__).resolve().parents[1] / "custom_components/sprsun"
        translations = [
            json.loads((root / filename).read_text())["entity"]["number"]
            for filename in ("strings.json", "translations/en.json", "translations/da.json")
        ]
        for register, raw, expected, new_value, new_raw, unit in (
            (50, 350, 35, 35.1, 351, "%"),
            (51, 400, 40, 40.1, 401, "rps"),
            (52, 60, 60, 61, 61, "min"),
            (53, 600, 60, 59.9, 599, "rps"),
            (54, 3, 3, 4, 4, "min"),
            (55, 650, 65, 64.9, 649, "rps"),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertAlmostEqual(entity.native_value, expected)
                self.assertEqual(entity._attr_native_unit_of_measurement, unit)
                self.assertEqual(
                    entity.entity_id,
                    f"number.sprsun_cgk_050v3l_{self.definitions[register]['id']}",
                )
                for translation in translations:
                    self.assertTrue(translation[entity._attr_translation_key]["name"])
                self.assertIn("Display", entity.extra_state_attributes["description"])
                await entity.async_set_native_value(new_value)
                entity.coordinator.client.write_register.assert_awaited_once_with(register, new_raw)
                entity.coordinator.async_request_refresh.assert_awaited_once()

    async def test_oil_recovery_writes_validate_and_report_failures(self):
        for register, invalid_values in (
            (50, (-1, 100.1, 35.05, math.nan)),
            (52, (-1, 1000, 60.5)),
            (53, (-1, 70.1, math.inf)),
        ):
            entity = self.make_entity(register, 0)
            for value in invalid_values:
                with self.subTest(register=register, value=value), self.assertRaises(RuntimeError):
                    await entity.async_set_native_value(value)
            entity.coordinator.client.write_register.assert_not_awaited()
            entity.coordinator.client.write_register.return_value = False
            with self.assertRaises(RuntimeError):
                await entity.async_set_native_value(1)
            entity.coordinator.async_request_refresh.assert_not_awaited()

    def test_compressor_speed_settings_are_capped_at_70_rps(self):
        for register in (
            51, 53, 55, 77, 81, 165, 169, 263,
            *range(265, 276), *range(116, 162, 5), *range(460, 466),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, 0)
                self.assertEqual(entity._attr_native_max_value, 70)

    async def test_cooling_and_hot_water_profiles(self):
        root = Path(__file__).resolve().parents[1] / "custom_components/sprsun"
        translations = [
            json.loads((root / filename).read_text())["entity"]["number"]
            for filename in ("strings.json", "translations/en.json", "translations/da.json")
        ]
        for register, raw, expected, changed, changed_raw in (
            (465, 349, 34.9, 35, 350),
            (460, 600, 60, 60.1, 601),
            (461, 650, 65, 64.9, 649),
            (462, 700, 70, 69.9, 699),
            (463, 700, 70, 69.9, 699),
            (464, 700, 70, 69.9, 699),
            (162, 50, 5, 5.1, 51),
            (163, 350, 35, 35.1, 351),
            (164, 95, 95, 94, 94),
            (165, 700, 70, 69.9, 699),
            (166, 50, 5, 5.1, 51),
            (167, 350, 35, 35.1, 351),
            (168, 95, 95, 94, 94),
            (169, 700, 70, 69.9, 699),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                entity.coordinator.data[0] = 0
                self.assertAlmostEqual(entity.native_value, expected)
                for translation in translations:
                    self.assertTrue(translation[entity._attr_translation_key]["name"])
                await entity.async_set_native_value(changed)
                entity.coordinator.client.write_register.assert_awaited_once_with(register, changed_raw)
                entity.coordinator.async_request_refresh.assert_awaited_once()

    async def test_cooling_profile_cannot_be_written_outside_cooling_mode(self):
        entity = self.make_entity(165, 700)
        entity.coordinator.data[0] = 1
        self.assertFalse(entity.available)
        with self.assertRaises(RuntimeError):
            await entity.async_set_native_value(60)
        entity.coordinator.client.write_register.assert_not_awaited()
        entity.coordinator.data[0] = 3
        self.assertTrue(entity.available)
        entity.coordinator.client.write_register.return_value = False
        with self.assertRaises(RuntimeError):
            await entity.async_set_native_value(60)
        entity.coordinator.async_request_refresh.assert_not_awaited()

    async def test_evi_startup_settings_follow_display_changes(self):
        root = Path(__file__).resolve().parents[1] / "custom_components/sprsun"
        translations = [
            json.loads((root / filename).read_text())["entity"]["number"]
            for filename in ("strings.json", "translations/en.json", "translations/da.json")
        ]
        for register, raw, expected, target, target_raw, unit in (
            (343, 451, 45.1, 45, 450, "°C"),
            (344, 9, 9, 8, 8, "%"),
            (345, 31, 31, 30, 30, "%"),
        ):
            with self.subTest(register=register):
                entity = self.make_entity(register, raw)
                self.assertAlmostEqual(entity.native_value, expected)
                self.assertEqual(entity._attr_native_unit_of_measurement, unit)
                for translation in translations:
                    self.assertTrue(translation[entity._attr_translation_key]["name"])
                await entity.async_set_native_value(target)
                entity.coordinator.client.write_register.assert_awaited_once_with(register, target_raw)

    async def test_ambient_mode_switch_temperature_is_scaled(self):
        entity = self.make_entity(297, 200)
        self.assertEqual(entity.native_value, 20.0)
        self.assertEqual((entity._attr_native_min_value, entity._attr_native_max_value), (10.0, 30.0))
        self.assertEqual(entity._attr_translation_key, "ambient_cooling_heating_switch_temp")
        self.assertEqual(entity._attr_unique_id, "sprsun_cgk_050v3l_number_297")
        self.assertEqual(entity.entity_id, "number.sprsun_cgk_050v3l_ambient_cooling_heating_switch_temp")
        await entity.async_set_native_value(20.5)
        entity.coordinator.client.write_register.assert_awaited_once_with(297, 205)

    async def test_ambient_mode_switch_offset_scales_and_explains_hysteresis(self):
        entity = self.make_entity(298, 40)
        self.assertEqual(entity.native_value, 4.0)
        self.assertEqual((entity._attr_native_min_value, entity._attr_native_max_value), (0.0, 20.0))
        self.assertEqual(entity._attr_translation_key, "ambient_cooling_heating_switch_offset")
        self.assertIn("hysterese", entity.extra_state_attributes["description"].lower())
        await entity.async_set_native_value(4.5)
        entity.coordinator.client.write_register.assert_awaited_once_with(298, 45)

    def test_schedule_numbers_follow_their_own_enable_coil(self):
        weekly = set(range(218, 246))
        time_of_day = {246, 247, 250, 251, 254, 255, 258, 259}
        tagged = {
            definition["register"]: definition["enabled_coil"]
            for definition in self.all_definitions
            if "enabled_coil" in definition
        }
        self.assertEqual(
            tagged, {**dict.fromkeys(weekly, 38), **dict.fromkeys(time_of_day, 39)}
        )
        for register, coil in tagged.items():
            with self.subTest(register=register):
                entity = self.make_entity(register, 0)
                entity.coordinator.data_coils = {38: False, 39: False}
                self.assertFalse(entity.available)
                entity.coordinator.data_coils[coil] = True
                self.assertTrue(entity.available)
                entity.coordinator.data_coils.clear()
                self.assertFalse(entity.available)
        for register in (73,):
            with self.subTest(unrelated_register=register):
                entity = self.make_entity(register, 0)
                entity.coordinator.data_coils = {}
                self.assertTrue(entity.available)

    def test_cooling_numbers_follow_selected_work_mode(self):
        tagged = {
            definition["register"]
            for definition in self.all_definitions
            if definition.get("available_modes") == (0, 3)
        }
        self.assertEqual(tagged, {72, *range(162, 170), *range(271, 276)})
        for register in tagged:
            entity = self.make_entity(register, 0)
            for mode, expected in ((0, True), (3, True), (1, False), (2, False), (4, False), (None, False)):
                with self.subTest(register=register, mode=mode):
                    entity.coordinator.data[0] = mode
                    self.assertEqual(entity.available, expected)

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

    async def test_defrost_minimum_compressor_speed_uses_display_scale(self):
        entity = self.make_entity(77, 300)
        self.assertEqual(entity.native_value, 30)
        self.assertEqual((entity._attr_native_min_value, entity._attr_native_max_value), (30, 70))
        self.assertEqual(entity._attr_native_unit_of_measurement, "rps")
        self.assertAlmostEqual(entity._attr_native_step, 0.1)
        await entity.async_set_native_value(30.1)
        entity.coordinator.client.write_register.assert_awaited_once_with(77, 301)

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
