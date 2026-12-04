"""Role safety tests; numeric examples are explicit unit-test fixtures.

Metadata keys/roles were checked read-only on GB10 on 2026-12-04, against
energy_source.meta and assets/caiso_original_20261203/handoff.json. The source
has 61 fields: actual=8, aggregated_actual=28, derived_actual=5, reanalysis=6,
external_forecast=9, attribute=4, timestamp=1. All 24,144 total-price spread
cells matched same-row RT minus DA within 1e-9; publication_verified is false.
The helper does not certify those inputs as historically available forecasts.
Running this helper in memory over the read-only database then admitted 24,099
solar observations, preserved 7,488 negative solar cells, and rejected 45 solar
nulls. DA, RT and the total/congestion/energy/loss spreads each admitted 24,144
values. All 24,144 GHG spreads remained missing; all 24,144 temperature rows
remained historical weather background. No input rows changed. This receipt
describes the 2026-12-04 source, not an assertion about future imported versions.
"""
from copy import deepcopy
import unittest

from cecep_console.energy_observations import observation_values, role_name


def source_fixture():
    """Small source-shaped schema, not measured business data."""
    fields = [
        {"key": "timestamp_utc", "role": "timestamp", "unit": "UTC"},
        {"key": "node", "role": "attribute", "unit": "标识"},
        {"key": "solar_actual_mw", "role": "actual", "unit": "MW",
         "spatial_scope": "NP15_renewable_aggregate"},
        {"key": "solar_da_forecast_mw", "role": "external_forecast", "unit": "MW"},
        {"key": "temperature_2m", "role": "reanalysis", "unit": "°C",
         "product": "historical_weather_archive", "provider": "Open-Meteo"},
    ]
    for suffix in ("", "_congestion", "_energy", "_loss", "_ghg"):
        common = {"unit": "USD/MWh", "provider": "CAISO",
                  "spatial_scope": "TH_NP15_GEN-APND", "native_time_semantics": "hour_start_utc"}
        fields.extend([
            {**common, "key": "dam_lmp"+suffix, "role": "actual", "aggregation": "value", "product": "PRC_LMP_DAM"},
            {**common, "key": "rt_lmp"+suffix, "role": "aggregated_actual", "aggregation": "mean", "product": "PRC_INTVL_LMP_RTM"},
            {**common, "key": "rt_minus_da_lmp"+suffix, "role": "derived_actual",
             "transform": f"rt_lmp{suffix} - dam_lmp{suffix}", "product": "original_rt_minus_da"},
        ])
    meta = {"fields": fields, "timezone": "UTC", "currency": "USD", "interval_minutes": 60,
            "time_column": "timestamp_utc", "source_mode": "public_reference", "publication_verified": False}
    values = {"timestamp_utc": "2025-01-01 00:00:00+00:00", "node": "TH_NP15_GEN-APND",
              "solar_actual_mw": -3.5, "solar_da_forecast_mw": 9.0, "temperature_2m": 12.0}
    for suffix in ("", "_congestion", "_energy", "_loss", "_ghg"):
        values.update({"dam_lmp"+suffix: -7.0, "rt_lmp"+suffix: -9.5, "rt_minus_da_lmp"+suffix: -2.5})
    return meta, values


class ObservationEligibility(unittest.TestCase):
    def setUp(self):
        self.meta, self.values = source_fixture()

    def field(self, key):
        return next(f for f in self.meta["fields"] if f["key"] == key)

    def decision(self, key):
        return observation_values(self.meta, self.values)["qualifications"][key]

    def test_preserves_negative_power_prices_and_real_zero(self):
        self.values["dam_lmp_ghg"] = 0
        self.values["rt_lmp_ghg"] = 0
        self.values["rt_minus_da_lmp_ghg"] = 0
        result = observation_values(self.meta, self.values)
        for key in ("solar_actual_mw", "dam_lmp", "rt_lmp", "dam_lmp_ghg", "rt_minus_da_lmp_ghg"):
            self.assertTrue(result["qualifications"][key]["eligible"], key)
            self.assertEqual(result["values"][key], self.values[key])

    def test_all_existing_spread_components_validate_original_value(self):
        result = observation_values(self.meta, self.values)
        for suffix in ("", "_congestion", "_energy", "_loss", "_ghg"):
            key = "rt_minus_da_lmp"+suffix
            q = result["qualifications"][key]
            self.assertTrue(q["eligible"])
            self.assertEqual(q["provenance"]["fields"], [key, "rt_lmp"+suffix, "dam_lmp"+suffix])
            self.assertIs(q["provenance"]["recomputed"], False)
            self.assertEqual(result["values"][key], -2.5)

    def test_research_correction_is_not_restored_via_original_role_or_parent(self):
        self.meta.update(source_mode="research_derived", parent_source_id="unit-test-parent")
        self.field("solar_actual_mw").update(role="research_correction", original_role="actual")
        result = observation_values(self.meta, self.values)
        self.assertIsNone(result["values"]["solar_actual_mw"])
        self.assertEqual(result["qualifications"]["solar_actual_mw"]["code"], "research_reference")
        self.assertEqual(result["values"]["dam_lmp"], -7.0)

    def test_source_forecast_and_weather_are_not_observations(self):
        result = observation_values(self.meta, self.values)
        for key, label in (("solar_da_forecast_mw", "源预报"), ("temperature_2m", "历史再分析")):
            self.assertIsNone(result["values"][key])
            self.assertEqual(result["qualifications"][key]["role_name"], label)
        self.assertIn("已有历史气象", result["qualifications"]["temperature_2m"]["reason"])

    def test_no_metadata_mutation_or_availability_invention(self):
        self.field("dam_lmp").update(available_at=None, issued_at=None)
        before = deepcopy((self.meta, self.values))
        result = observation_values(self.meta, self.values)
        self.assertEqual((self.meta, self.values), before)
        self.assertTrue(result["qualifications"]["dam_lmp"]["eligible"])
        self.assertNotIn("available_at", result)
        self.assertNotIn("visible", result["qualifications"]["dam_lmp"])

    def test_publication_time_does_not_change_role_eligibility(self):
        before = observation_values(self.meta, self.values)
        self.meta["publication_verified"] = True
        self.field("dam_lmp")["available_at"] = "2030-01-01T00:00:00Z"
        self.assertEqual(observation_values(self.meta, self.values), before)

    def test_missing_does_not_become_zero_or_recomputed_spread(self):
        for key in ("solar_actual_mw", "rt_minus_da_lmp"):
            self.values[key] = None
            result = observation_values(self.meta, self.values)
            self.assertIsNone(result["values"][key])
            self.assertEqual(result["qualifications"][key]["code"], "missing_value")

    def test_boolean_nonfinite_and_numeric_text_are_rejected(self):
        for value in (True, False, float("nan"), float("inf"), -float("inf"), "1.0", "", [], {}, 10**400):
            with self.subTest(value=repr(value)[:35]):
                self.values["solar_actual_mw"] = value
                self.assertEqual(self.decision("solar_actual_mw")["code"], "invalid_number")
                self.assertIsNone(observation_values(self.meta, self.values)["values"]["solar_actual_mw"])

    def test_unknown_role_and_undeclared_actual_named_field_fail_closed(self):
        self.values["unregistered_actual"] = 4
        for role in ("unknown", None, ["actual", "research_correction"], {"actual": True}):
            self.field("solar_actual_mw")["role"] = role
            result = observation_values(self.meta, self.values)
            self.assertEqual(result["qualifications"]["solar_actual_mw"]["code"], "role_not_observation")
            self.assertEqual(result["qualifications"]["unregistered_actual"]["code"], "unknown_field")
            self.assertEqual(role_name(role), "角色未核验")

    def test_duplicate_roles_are_ambiguous_even_if_one_is_actual(self):
        self.meta["fields"].append({**self.field("dam_lmp"), "role": "research_correction"})
        self.assertEqual(self.decision("dam_lmp")["code"], "ambiguous_field")
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "unqualified_components")

    def test_corrected_component_blocks_unchanged_derived_cell(self):
        for key in ("dam_lmp", "rt_lmp"):
            with self.subTest(key=key):
                self.setUp()
                self.field(key).update(role="research_correction", original_role="actual")
                self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "unqualified_components")

    def test_forecast_missing_and_nonfinite_components_block_spread(self):
        for role, value in (("external_forecast", -7.0), ("actual", None), ("actual", True), ("actual", float("inf"))):
            self.field("dam_lmp")["role"] = role
            self.values["dam_lmp"] = value
            self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "unqualified_components")

    def test_derived_correction_never_uses_valid_components_as_fallback(self):
        self.field("rt_minus_da_lmp").update(role="research_correction", original_role="derived_actual")
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "research_reference")
        self.assertIsNone(observation_values(self.meta, self.values)["values"]["rt_minus_da_lmp"])

    def test_spread_cannot_be_relabelled_plain_actual(self):
        self.field("rt_minus_da_lmp")["role"] = "actual"
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "derivation_role_mismatch")

    def test_unknown_derived_contract_is_not_guessed_from_formula(self):
        self.meta["fields"].append({"key": "custom_actual", "role": "derived_actual", "transform": "rt_lmp - dam_lmp"})
        self.values["custom_actual"] = -2.5
        self.assertEqual(self.decision("custom_actual")["code"], "unsupported_derivation")

    def test_wrong_transform_and_wrong_numeric_value_are_rejected(self):
        self.field("rt_minus_da_lmp")["transform"] = "dam_lmp - rt_lmp"
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "transform_mismatch")
        self.field("rt_minus_da_lmp")["transform"] = "rt_lmp - dam_lmp"
        self.values["rt_minus_da_lmp"] = 2.5
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "derived_value_mismatch")
        self.assertEqual(self.values["rt_minus_da_lmp"], 2.5)

    def test_tolerance_is_absolute_and_does_not_expand_for_large_prices(self):
        self.values.update(dam_lmp=1000000.0, rt_lmp=2000000.0, rt_minus_da_lmp=1000000.00001)
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "derived_value_mismatch")

    def test_source_scope_and_aggregation_must_match(self):
        cases = (("provider", "Other", "component_source_mismatch"),
                 ("product", "forecast", "component_source_mismatch"),
                 ("spatial_scope", "other_node", "spatial_mismatch"),
                 ("spatial_scope", None, "spatial_mismatch"),
                 ("aggregation", "last", "aggregation_mismatch"),
                 ("native_time_semantics", "preceding_hour_mean", "hour_alignment_unverified"))
        for key, value, code in cases:
            with self.subTest(key=key, value=value):
                self.setUp()
                self.field("rt_lmp")[key] = value
                self.assertEqual(self.decision("rt_minus_da_lmp")["code"], code)
        self.setUp()
        self.values["node"] = "other_node"
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "row_scope_mismatch")

    def test_unit_currency_and_hour_contracts_are_explicit(self):
        self.field("solar_actual_mw")["unit"] = "kW"
        self.assertEqual(self.decision("solar_actual_mw")["code"], "unit_mismatch")
        self.field("rt_lmp")["unit"] = "CNY/MWh"
        self.assertEqual(self.decision("rt_lmp")["code"], "unit_mismatch")
        self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "unqualified_components")
        for key, value, code in (("currency", "CNY", "currency_or_unit_mismatch"),
                                 ("currency", None, "currency_or_unit_mismatch"),
                                 ("timezone", "America/Los_Angeles", "hour_alignment_unverified"),
                                 ("interval_minutes", 15, "hour_alignment_unverified")):
            self.setUp()
            self.meta[key] = value
            self.assertEqual(self.decision("rt_minus_da_lmp")["code"], code)

    def test_same_row_hour_requires_valid_utc_clock(self):
        for clock in (None, "invalid", "2025-01-01T00:15:00Z", "2025-01-01T00:00:00", "2025-01-01T00:00:00-08:00"):
            self.values["timestamp_utc"] = clock
            self.assertEqual(self.decision("rt_minus_da_lmp")["code"], "row_hour_unverified")

    def test_missing_schema_has_explanations_for_required_targets(self):
        result = observation_values({}, {})
        self.assertEqual(set(result["values"]), {"solar_actual_mw", "dam_lmp", "rt_lmp", "rt_minus_da_lmp"})
        self.assertTrue(all(q["code"] == "unknown_field" for q in result["qualifications"].values()))
        for meta, values in ((None, {}), ({}, None)):
            with self.assertRaises(ValueError):
                observation_values(meta, values)

    def test_business_labels_cover_real_source_and_correction_roles(self):
        self.assertEqual(role_name("derived_actual"), "实际派生值")
        self.assertEqual(role_name("research_correction"), "人工研究修正")
        self.assertEqual(role_name("attribute"), "来源属性")
        self.assertEqual(role_name("historical_reanalysis"), "历史再分析")


if __name__ == "__main__":
    unittest.main()
