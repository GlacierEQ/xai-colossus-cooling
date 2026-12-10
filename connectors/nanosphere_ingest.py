"""
connectors/nanosphere_ingest.py
xai-colossus-cooling | APEX Architecture

Consumes the circuit_manifest.json exported by xai-colossus-nanosphere
and merges fluid thermal properties into the cooling circuit state.

Contract:
  - Reads: integration/circuit_manifest.json (written by nanosphere_model.export_circuit_manifest)
  - Validates: legacy and versioned modeled circuit fields before publishing a snapshot
  - Emits:  updated CircuitFluidState per zone into apex_core/thermal_orchestrator
  - Alerts: degradation_pct > 15 triggers replacement_alert to audit_logs
"""

from __future__ import annotations

import datetime
import json
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

MODELED_MANIFEST_SCHEMA = "glaciereq.nanofluid-circuit-manifest.v1"
WATER_CONDUCTIVITY_W_MK = 0.613
MODELED_EVIDENCE = "MODELED_SCENARIO_NOT_TELEMETRY"


# --- Zone / Circuit ID alignment map ---
# Maps nanosphere circuit_id keys to cooling zone IDs used in power_state.json
# Edit this map as circuits come online; it is the single source of truth
# for cross-repo ID translation.
CIRCUIT_TO_ZONE: dict[str, str] = {
    "CIRCUIT-01": "ZONE-A",
    "CIRCUIT-02": "ZONE-A",
    "CIRCUIT-03": "ZONE-B",
    "CIRCUIT-04": "ZONE-B",
    "CIRCUIT-05": "ZONE-C",
    "CIRCUIT-06": "ZONE-C",
    "CIRCUIT-07": "ZONE-D",
    "CIRCUIT-08": "ZONE-D",
}


@dataclass
class CircuitFluidState:
    """Fluid thermal properties for a single cooling circuit."""

    circuit_id: str
    zone_id: str
    nanoparticle: str
    volume_fraction_pct: float
    effective_conductivity_w_mk: float
    degradation_pct: float
    status: str
    replacement_due: bool
    ingested_at: str = field(
        default_factory=lambda: datetime.datetime.now(datetime.timezone.utc).isoformat()
    )

    evidence_state: str = "LEGACY_MANIFEST_DECLARATION"
    water_reference_conductivity_w_mk: float = WATER_CONDUCTIVITY_W_MK

    @property
    def conductivity_enhancement_vs_water(self) -> float:
        """Fractional enhancement against the manifest or legacy water reference."""
        return self.effective_conductivity_w_mk / self.water_reference_conductivity_w_mk - 1.0


def _numeric_field(entry: dict, key: str) -> float:
    value = entry.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{key} must be a finite number")
    if not math.isfinite(value):
        raise ValueError(f"{key} must be a finite number")
    return float(value)


def _fluid_state(entry: dict, modeled: bool) -> CircuitFluidState:
    if not isinstance(entry, dict):
        raise ValueError("circuit entry must be an object")
    circuit_id = entry.get("circuit_id")
    if not isinstance(circuit_id, str) or not circuit_id.strip():
        raise ValueError("circuit_id must be a non-empty string")
    prefix = "modeled_" if modeled else ""
    conductivity = _numeric_field(entry, f"{prefix}effective_conductivity_w_mk")
    water_reference = WATER_CONDUCTIVITY_W_MK
    reference_key = "modeled_water_reference_conductivity_w_mk"
    if modeled and reference_key in entry:
        water_reference = _numeric_field(entry, reference_key)
        if water_reference <= 0.0:
            raise ValueError(f"{reference_key} must be positive")
    degradation = _numeric_field(entry, f"{prefix}degradation_pct")
    volume_fraction = _numeric_field(entry, "volume_fraction_pct")
    if conductivity <= 0.0:
        raise ValueError("effective conductivity must be positive")
    if not 0.0 <= degradation <= 100.0 or not 0.0 <= volume_fraction <= 10.0:
        raise ValueError("degradation or volume fraction is outside the manifest range")
    replacement_due = entry.get("replacement_due")
    if not isinstance(replacement_due, bool):
        raise ValueError("replacement_due must be a boolean")
    zone = CIRCUIT_TO_ZONE.get(circuit_id, "UNKNOWN")
    if zone == "UNKNOWN":
        logger.warning("No zone mapping for circuit %s", circuit_id)
    return CircuitFluidState(
        circuit_id=circuit_id,
        zone_id=zone,
        nanoparticle=entry["nanoparticle"],
        volume_fraction_pct=volume_fraction,
        effective_conductivity_w_mk=conductivity,
        degradation_pct=degradation,
        status=entry["status"],
        replacement_due=replacement_due,
        evidence_state=MODELED_EVIDENCE if modeled else "LEGACY_MANIFEST_DECLARATION",
        water_reference_conductivity_w_mk=water_reference,
    )


class NanosphereIngest:
    """
    Pulls the latest nanosphere circuit manifest and builds a zone-keyed
    dict of CircuitFluidState objects for consumption by thermal_orchestrator.
    """

    def __init__(
        self,
        manifest_path: str = "integration/circuit_manifest.json",
        alert_log_path: str = "audit_logs/fluid_replacement_alerts.ndjson",
    ):
        self.manifest_path = Path(manifest_path)
        self.alert_log_path = Path(alert_log_path)
        self._states: dict[str, CircuitFluidState] = {}

    def load(self) -> dict[str, CircuitFluidState]:
        """Load and validate the manifest; return circuit_id-keyed state dict."""
        self._states = {}
        try:
            with self.manifest_path.open(encoding="utf-8") as stream:
                manifest = json.load(stream)
        except FileNotFoundError:
            logger.warning("Nanosphere manifest not found at %s", self.manifest_path)
            return {}

        if not isinstance(manifest, dict) or not isinstance(manifest.get("circuits"), list):
            raise ValueError("fluid manifest must contain a circuits list")
        schema = manifest.get("schema")
        if schema is not None and schema != MODELED_MANIFEST_SCHEMA:
            raise ValueError(f"unrecognized fluid manifest schema: {schema}")
        modeled = schema == MODELED_MANIFEST_SCHEMA
        if modeled and manifest.get("evidence_state") != MODELED_EVIDENCE:
            raise ValueError("versioned fluid manifest must declare modeled scenario evidence")

        states: dict[str, CircuitFluidState] = {}
        for entry in manifest["circuits"]:
            state = _fluid_state(entry, modeled)
            if state.circuit_id in states:
                raise ValueError(f"duplicate circuit_id: {state.circuit_id}")
            states[state.circuit_id] = state
        self._states = states
        for state in states.values():
            if state.replacement_due:
                self._emit_replacement_alert(state)

        logger.info("Loaded fluid state for %d circuits", len(self._states))
        return self._states

    def by_zone(self) -> dict[str, list[CircuitFluidState]]:
        """Return states grouped by zone_id for thermal_orchestrator consumption."""
        zones: dict[str, list[CircuitFluidState]] = {}
        for state in self._states.values():
            zones.setdefault(state.zone_id, []).append(state)
        return zones

    def worst_degradation_by_zone(self) -> dict[str, float]:
        """Return the worst (highest) degradation_pct per zone."""
        return {
            zone: max(s.degradation_pct for s in states)
            for zone, states in self.by_zone().items()
        }

    def mean_conductivity_by_zone(self) -> dict[str, float]:
        """Return the mean effective conductivity (W/m·K) per zone."""
        result = {}
        for zone, states in self.by_zone().items():
            result[zone] = sum(s.effective_conductivity_w_mk for s in states) / len(
                states
            )
        return result

    def conductivity_factors_by_zone(self) -> dict[str, float]:
        """Average circuit conductivity ratios against their own references."""
        return {
            zone: math.fsum(
                state.effective_conductivity_w_mk / state.water_reference_conductivity_w_mk
                for state in states
            ) / len(states)
            for zone, states in self.by_zone().items()
        }

    def _emit_replacement_alert(self, state: CircuitFluidState) -> None:
        now = datetime.datetime.now(datetime.timezone.utc)
        alert = {
            "alert_id": f"FLUID-REPLACE-{state.circuit_id}-{now.date().isoformat()}",
            "timestamp": now.isoformat(),
            "circuit_id": state.circuit_id,
            "zone_id": state.zone_id,
            "degradation_pct": state.degradation_pct,
            "status": state.status,
            "evidence_state": state.evidence_state,
            "action": (
                "REVIEW_MODELED_REPLACEMENT"
                if state.evidence_state == MODELED_EVIDENCE
                else "SCHEDULE_FLUID_REPLACEMENT"
            ),
        }
        self.alert_log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.alert_log_path, "a") as f:
            f.write(json.dumps(alert) + "\n")
        logger.warning(
            "FLUID REPLACEMENT ALERT: %s (zone %s) degradation=%.1f%%",
            state.circuit_id,
            state.zone_id,
            state.degradation_pct,
        )


def get_zone_conductivity_factors(
    manifest_path: str = "integration/circuit_manifest.json",
) -> dict[str, float]:
    """
    Convenience function for thermal_orchestrator:
    Returns a zone_id -> conductivity_enhancement_factor dict.
    Factor of 1.0 means pure water. Factor of 1.05 means 5% enhancement.
    """
    ingest = NanosphereIngest(manifest_path=manifest_path)
    ingest.load()
    return ingest.conductivity_factors_by_zone()
