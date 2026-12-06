"""Tests for transcribed water-plant hydraulics and Phase 6 power-systems modules."""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

from water_plant_core import VerticalWaterPlantStack

REPO_ROOT = Path(__file__).resolve().parents[1]
POWER_DIR = REPO_ROOT / "connectors" / "power-systems"


def _load_power_package():
    pkg_name = "power_systems_pkg"
    if pkg_name not in sys.modules:
        pkg = types.ModuleType(pkg_name)
        pkg.__path__ = [str(POWER_DIR)]
        sys.modules[pkg_name] = pkg
    loaded = {}
    for mod_name in ("substation", "transfer_switch", "turbine_array", "power_orchestrator"):
        fqn = f"{pkg_name}.{mod_name}"
        spec = importlib.util.spec_from_file_location(fqn, POWER_DIR / f"{mod_name}.py")
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[fqn] = mod
        spec.loader.exec_module(mod)
        loaded[mod_name] = mod
    return loaded


def test_water_plant_stack_hydraulics_and_thermal_balance():
    stack = VerticalWaterPlantStack()
    report = stack.full_system_report()
    assert report["flow_capacity_lpm"] > 0
    assert report["tiers"]["tier_1_pump"]["power_kw"] > 0
    assert (
        report["tiers"]["tier_2_hx_primary"]["effective_capacity_mw"]
        <= report["tiers"]["tier_2_hx_primary"]["capacity_mw"]
    )
    assert len(report["tiers"]["tier_3_filtration"]["stages"]) >= 3


def test_water_plant_pressure_profile_and_efficiency():
    stack = VerticalWaterPlantStack()
    profile = stack.pressure_profile()
    assert isinstance(profile, dict) and len(profile) > 0
    assert stack.total_power_draw_kw() > 0
    metrics = stack.efficiency_metrics()
    assert isinstance(metrics, dict) and len(metrics) > 0


def test_power_systems_package_loads_and_exposes_orchestrator():
    mods = _load_power_package()
    assert hasattr(mods["substation"], "SubstationController")
    assert hasattr(mods["power_orchestrator"], "PowerOrchestrator")


def test_pue_calculator_real_efficiency_math():
    from ops.pue_calculator import PUECalculator

    calc = PUECalculator()
    s1 = calc.record(
        it_load_kw=1000.0,
        total_facility_kw=1150.0,
        cooling_kw=120.0,
        water_consumed_litres=500.0,
    )
    s2 = calc.record(
        it_load_kw=1000.0,
        total_facility_kw=1125.0,
        cooling_kw=100.0,
        water_consumed_litres=450.0,
    )
    assert s1.pue == pytest.approx(1.15)
    assert s2.pue == pytest.approx(1.125)
    assert s1.wci_ml_per_kwh == pytest.approx(500.0)
    assert calc.stats()["samples"] == 2

