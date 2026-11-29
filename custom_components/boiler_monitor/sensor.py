"""Sensors for Boiler Monitor."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower, UnitOfPressure, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    CONF_VOLUME_FLOW,
    CONF_DHW,
    CONF_FLAME,
    CONF_FLOW_SETPOINT,
    CONF_GAS,
    CONF_MODULATION,
    CONF_POWER_MAX,
    CONF_STARTS,
    CONF_FLOW_TEMP,
    CONF_INDOOR_TEMPS,
    CONF_PRESSURE,
    CONF_RETURN_TEMP,
    CONF_THERMOREG,
    CONF_THERMOSTAT,
    CONF_WEATHER,
    DOMAIN,
    HAS_ENERGY,
    HAS_OUTDOOR,
    MODE_CURVE,
    MODE_FIXED,
    STATUS_DEMAND,
    STATUS_DHW,
    STATUS_HEATING,
    STATUS_IDLE,
    STATUS_OFF_SEASON,
    STATUS_UNAVAILABLE,
)
from .comfort import VERDICTS
from .entity import BoilerEntity
from .monitor import BoilerMonitor

M = SensorStateClass.MEASUREMENT


@dataclass(frozen=True, kw_only=True)
class BoilerSensorDescription(SensorEntityDescription):
    stat: str


SENSORS: tuple[BoilerSensorDescription, ...] = (
    BoilerSensorDescription(key="hydraulic_power_kw", stat="hydraulic_power_kw", translation_key="hydraulic_power_kw", icon="mdi:radiator", device_class=SensorDeviceClass.POWER, state_class=M, native_unit_of_measurement=UnitOfPower.KILO_WATT, suggested_display_precision=2),
    BoilerSensorDescription(key="volume_flow_lph", stat="volume_flow_lph", translation_key="volume_flow_lph", icon="mdi:waves-arrow-right", device_class=SensorDeviceClass.VOLUME_FLOW_RATE, state_class=M, native_unit_of_measurement="L/h", suggested_display_precision=1),
    BoilerSensorDescription(key="cycles_today", stat="cycles_today", translation_key="cycles_today", icon="mdi:counter", native_unit_of_measurement="cycles"),
    BoilerSensorDescription(key="short_cycles_today", stat="short_cycles_today", translation_key="short_cycles_today", icon="mdi:sync-alert", native_unit_of_measurement="cycles"),
    BoilerSensorDescription(key="cycles_per_hour", stat="cycles_per_hour", translation_key="cycles_per_hour", icon="mdi:repeat", state_class=M, native_unit_of_measurement="cycles/h", suggested_display_precision=2),
    BoilerSensorDescription(key="avg_burn", stat="avg_burn_min", translation_key="avg_burn", icon="mdi:fire", device_class=SensorDeviceClass.DURATION, state_class=M, native_unit_of_measurement=UnitOfTime.MINUTES, suggested_display_precision=1),
    BoilerSensorDescription(key="avg_off", stat="avg_off_min", translation_key="avg_off", icon="mdi:fire-off", device_class=SensorDeviceClass.DURATION, state_class=M, native_unit_of_measurement=UnitOfTime.MINUTES, suggested_display_precision=1),
    BoilerSensorDescription(key="last_burn", stat="last_burn_min", translation_key="last_burn", icon="mdi:timer-outline", device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.MINUTES, suggested_display_precision=1),
    BoilerSensorDescription(key="duty_cycle", stat="duty_cycle", translation_key="duty_cycle", icon="mdi:percent", state_class=M, native_unit_of_measurement=PERCENTAGE, suggested_display_precision=1),
    BoilerSensorDescription(key="burn_time_today", stat="burn_hours_today", translation_key="burn_time_today", icon="mdi:fire-circle", device_class=SensorDeviceClass.DURATION, state_class=SensorStateClass.TOTAL_INCREASING, native_unit_of_measurement=UnitOfTime.HOURS, suggested_display_precision=2),
    BoilerSensorDescription(key="demand_time_today", stat="demand_hours_today", translation_key="demand_time_today", icon="mdi:thermostat", device_class=SensorDeviceClass.DURATION, state_class=SensorStateClass.TOTAL_INCREASING, native_unit_of_measurement=UnitOfTime.HOURS, suggested_display_precision=2),
    BoilerSensorDescription(key="heat_power", stat="heat_power_kw", translation_key="heat_power", icon="mdi:fire", device_class=SensorDeviceClass.POWER, state_class=M, native_unit_of_measurement=UnitOfPower.KILO_WATT, suggested_display_precision=1),
    BoilerSensorDescription(key="energy_today", stat="energy_today_kwh", translation_key="energy_today", icon="mdi:radiator", device_class=SensorDeviceClass.ENERGY, state_class=SensorStateClass.TOTAL_INCREASING, native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR, suggested_display_precision=1),
    BoilerSensorDescription(key="energy_per_hdd", stat="energy_per_hdd", translation_key="energy_per_hdd", icon="mdi:chart-line", state_class=M, native_unit_of_measurement="kWh/°C·day", suggested_display_precision=2),
    BoilerSensorDescription(key="modulation", stat="modulation", translation_key="modulation", icon="mdi:tune-vertical", state_class=M, native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0),
    BoilerSensorDescription(key="modulation_avg", stat="modulation_avg_24h", translation_key="modulation_avg", icon="mdi:tune-vertical", state_class=M, native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0),
    BoilerSensorDescription(key="modulation_low", stat="modulation_low_24h", translation_key="modulation_low", icon="mdi:arrow-collapse-down", state_class=M, native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0),
    BoilerSensorDescription(key="boiler_starts_today", stat="boiler_starts_today", translation_key="boiler_starts_today", icon="mdi:counter", state_class=SensorStateClass.TOTAL_INCREASING, native_unit_of_measurement="starts"),
    BoilerSensorDescription(key="boiler_starts_per_hour", stat="boiler_starts_per_hour", translation_key="boiler_starts_per_hour", icon="mdi:repeat", state_class=M, native_unit_of_measurement="starts/h", suggested_display_precision=1),
    BoilerSensorDescription(key="gas_today", stat="gas_today", translation_key="gas_today", icon="mdi:meter-gas", state_class=SensorStateClass.TOTAL_INCREASING, suggested_display_precision=2),
    BoilerSensorDescription(key="gas_per_hdd", stat="gas_per_hdd", translation_key="gas_per_hdd", icon="mdi:chart-line", state_class=M, suggested_display_precision=3),
    BoilerSensorDescription(key="heat_loss", stat="heat_loss_w_per_k", translation_key="heat_loss", icon="mdi:home-export-outline", state_class=M, native_unit_of_measurement="W/°C", suggested_display_precision=0),
    BoilerSensorDescription(key="recommended_flow_at_0", stat="recommended_flow_at_0", translation_key="recommended_flow_at_0", icon="mdi:chart-bell-curve-cumulative", device_class=SensorDeviceClass.TEMPERATURE, state_class=M, native_unit_of_measurement=UnitOfTemperature.CELSIUS, suggested_display_precision=0),
    BoilerSensorDescription(key="recommended_curve_slope", stat="recommended_curve_slope", translation_key="recommended_curve_slope", icon="mdi:chart-line-variant", state_class=M, native_unit_of_measurement="°C/°C", suggested_display_precision=2),
    BoilerSensorDescription(key="flame_share", stat="flame_share", translation_key="flame_share", icon="mdi:fire-alert", state_class=M, native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0),
    BoilerSensorDescription(key="starts_per_demand_hour", stat="starts_per_demand_hour", translation_key="starts_per_demand_hour", icon="mdi:fire-circle", state_class=M, native_unit_of_measurement="starts/h", suggested_display_precision=1),
    BoilerSensorDescription(key="condensing_ratio", stat="condensing_ratio", translation_key="condensing_ratio", icon="mdi:water-percent", state_class=M, native_unit_of_measurement=PERCENTAGE, suggested_display_precision=0),
    BoilerSensorDescription(key="delta_t", stat="delta_t", translation_key="delta_t", icon="mdi:thermometer-lines", device_class=SensorDeviceClass.TEMPERATURE, state_class=M, native_unit_of_measurement=UnitOfTemperature.CELSIUS, suggested_display_precision=1),
    BoilerSensorDescription(key="heating_rate", stat="heating_rate", translation_key="heating_rate", icon="mdi:home-thermometer", state_class=M, native_unit_of_measurement="°C/h", suggested_display_precision=2),
    BoilerSensorDescription(key="balance_point", stat="balance_point", translation_key="balance_point", icon="mdi:scale-balance", device_class=SensorDeviceClass.TEMPERATURE, native_unit_of_measurement=UnitOfTemperature.CELSIUS, suggested_display_precision=1),
    BoilerSensorDescription(key="regulation_mode", stat="regulation_mode", translation_key="regulation_mode", icon="mdi:chart-bell-curve-cumulative", device_class=SensorDeviceClass.ENUM, options=[MODE_CURVE, MODE_FIXED]),
    BoilerSensorDescription(key="flow_deviation", stat="flow_deviation", translation_key="flow_deviation", icon="mdi:thermometer-chevron-up", device_class=SensorDeviceClass.TEMPERATURE, state_class=M, native_unit_of_measurement=UnitOfTemperature.CELSIUS, suggested_display_precision=1),
    BoilerSensorDescription(key="curve_slope", stat="curve_slope", translation_key="curve_slope", icon="mdi:slope-uphill", state_class=M, native_unit_of_measurement="°C/°C", suggested_display_precision=2),
    BoilerSensorDescription(key="pressure_change_7d", stat="pressure_change_7d", translation_key="pressure_change_7d", icon="mdi:gauge", device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR, suggested_display_precision=2),
    BoilerSensorDescription(key="comfort_verdict", stat="comfort_verdict", translation_key="comfort_verdict", icon="mdi:home-thermometer-outline", device_class=SensorDeviceClass.ENUM, options=VERDICTS),
    BoilerSensorDescription(key="comfort_gap", stat="comfort_gap_24h", translation_key="comfort_gap", icon="mdi:thermometer-minus", device_class=SensorDeviceClass.TEMPERATURE, state_class=M, native_unit_of_measurement=UnitOfTemperature.CELSIUS, suggested_display_precision=1),
    BoilerSensorDescription(key="heatup_rate", stat="heatup_rate", translation_key="heatup_rate", icon="mdi:timer-sand", state_class=M, native_unit_of_measurement="min/°C", suggested_display_precision=0),
    BoilerSensorDescription(key="preheat_time", stat="preheat_minutes", translation_key="preheat_time", icon="mdi:clock-start", device_class=SensorDeviceClass.DURATION, native_unit_of_measurement=UnitOfTime.MINUTES, suggested_display_precision=0),
    BoilerSensorDescription(key="burn_per_hdd", stat="burn_per_hdd", translation_key="burn_per_hdd", icon="mdi:chart-line", state_class=M, native_unit_of_measurement="h/°C·day", suggested_display_precision=3),
)

STATUS_DESC = SensorEntityDescription(
    key="status",
    translation_key="status",
    icon="mdi:water-boiler",
    device_class=SensorDeviceClass.ENUM,
    options=[STATUS_HEATING, STATUS_DEMAND, STATUS_DHW, STATUS_IDLE, STATUS_OFF_SEASON, STATUS_UNAVAILABLE],
)

# Needed by entities that don't depend on optional sensors
REQUIRES: dict[str, tuple[str, ...]] = {
    "hydraulic_power_kw": (CONF_VOLUME_FLOW, CONF_FLOW_TEMP, CONF_RETURN_TEMP),
    "volume_flow_lph": (CONF_VOLUME_FLOW,),
    "condensing_ratio": (CONF_RETURN_TEMP,),
    "heat_power": (CONF_MODULATION, CONF_POWER_MAX),
    "energy_today": (CONF_MODULATION, CONF_POWER_MAX),
    "energy_per_hdd": (CONF_MODULATION, CONF_POWER_MAX, HAS_OUTDOOR),
    "modulation": (CONF_MODULATION,),
    "modulation_avg": (CONF_MODULATION,),
    "modulation_low": (CONF_MODULATION,),
    "boiler_starts_today": (CONF_STARTS,),
    "boiler_starts_per_hour": (CONF_STARTS,),
    "gas_today": (CONF_GAS,),
    "gas_per_hdd": (CONF_GAS, HAS_OUTDOOR),
    "heat_loss": (CONF_INDOOR_TEMPS, HAS_OUTDOOR, HAS_ENERGY),
    "recommended_flow_at_0": (CONF_FLOW_TEMP, CONF_THERMOSTAT, HAS_OUTDOOR),
    "recommended_curve_slope": (CONF_FLOW_TEMP, CONF_THERMOSTAT, HAS_OUTDOOR),
    "demand_time_today": (CONF_FLAME,),
    "flame_share": (CONF_FLAME,),
    "starts_per_demand_hour": (CONF_FLAME,),
    "delta_t": (CONF_FLOW_TEMP, CONF_RETURN_TEMP),
    "heating_rate": (CONF_INDOOR_TEMPS,),
    "balance_point": (HAS_OUTDOOR,),
    "burn_per_hdd": (HAS_OUTDOOR,),
    "regulation_mode": (CONF_THERMOREG,),
    "flow_deviation": (CONF_FLOW_TEMP, CONF_FLOW_SETPOINT),
    "curve_slope": (CONF_FLOW_SETPOINT, HAS_OUTDOOR),
    "pressure_change_7d": (CONF_PRESSURE,),
    "comfort_verdict": (CONF_THERMOSTAT, HAS_OUTDOOR),
    "comfort_gap": (CONF_THERMOSTAT,),
    "preheat_time": (CONF_THERMOSTAT,),
}
# Need at least ONE of these
REQUIRES_ANY: dict[str, tuple[str, ...]] = {
    "heatup_rate": (CONF_INDOOR_TEMPS, CONF_THERMOSTAT),
}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    monitor: BoilerMonitor = entry.runtime_data
    cfg = monitor.cfg
    ents: list[SensorEntity] = [BoilerStatusSensor(monitor, STATUS_DESC)]
    def has(key: str) -> bool:
        if key == HAS_OUTDOOR:
            return monitor.has_outdoor
        if key == HAS_ENERGY:
            return monitor.has_power or bool(cfg.get(CONF_GAS))
        return bool(cfg.get(key))

    for d in SENSORS:
        if all(has(k) for k in REQUIRES.get(d.key, ())) and (
            d.key not in REQUIRES_ANY or any(has(k) for k in REQUIRES_ANY[d.key])
        ):
            ents.append(BoilerStatSensor(monitor, d))
    async_add_entities(ents)


class BoilerStatSensor(BoilerEntity, SensorEntity):
    entity_description: BoilerSensorDescription

    @property
    def native_value(self) -> Any:
        return self.monitor.stats().get(self.entity_description.stat)

    @property
    def native_unit_of_measurement(self) -> str | None:
        # gas follows the unit of the meter (m³, kWh, ft³ ...)
        key = self.entity_description.key
        if key in ("gas_today", "gas_per_hdd"):
            unit = self.monitor.source_unit(CONF_GAS) or "m³"
            return unit if key == "gas_today" else f"{unit}/°C·day"
        return super().native_unit_of_measurement

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        key = self.entity_description.key
        if key == "comfort_verdict":
            return self.monitor.comfort()
        if key == "heatup_rate":
            model = self.monitor.heatup_model() or {}
            last = self.monitor.heatups[-1] if self.monitor.heatups else None
            return {**model, "last_event": last}
        if key != "condensing_ratio":
            return None
        s = self.monitor.stats()
        return {
            "return_threshold": self.monitor.return_threshold,
            "condensing_minutes_24h": s.get("condensing_minutes"),
            "burning_minutes_sampled_24h": s.get("burning_sampled_minutes"),
            "return_max_while_burning_24h": s.get("return_max_24h"),
        }


class BoilerStatusSensor(BoilerEntity, SensorEntity):
    """Main entity: status + everything the card needs as attributes."""

    _unrecorded_attributes = frozenset(
        {"timeline", "demand_timeline", "source_units", "daily", "regression", "entities", "stats", "thresholds", "curve_points", "curve_fit", "comfort_points", "comfort", "heatups", "heatup_model", "heat_loss", "curve_advice"}
    )

    @property
    def native_value(self) -> str:
        return self.monitor.status

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        m = self.monitor
        cfg = m.cfg
        reg = er.async_get(self.hass)
        entities = {}
        for e in reg.entities.get_entries_for_config_entry_id(m.entry.entry_id):
            key = e.unique_id.removeprefix(f"{m.entry.entry_id}_")
            entities[key] = e.entity_id
        return {
            "monitor": DOMAIN,
            "stats": m.stats(),
            "flow": m.flow_temp(),
            "return": m.return_temp(),
            "outdoor": m.outdoor_temp(),
            "indoor": None if (v := m.indoor_avg()) is None else round(v, 2),
            "short_cycling": m.short_cycling,
            "condensation_lost": m.condensation_lost,
            "heating_ineffective": m.heating_ineffective,
            "pressure_problem": m.pressure_problem,
            "flow_target": m.flow_target(),
            "pressure": m.pressure(),
            "regulation_mode": m.regulation_mode,
            "thresholds": {
                "short_cycle_min": round(m.short_cycle_s / 60, 1),
                "return": m.return_threshold,
                "pressure_min": float(m._opt("pressure_min", 1.0)),
                "pressure_max": float(m._opt("pressure_max", 2.5)),
            },
            "sources": {
                "burner": cfg.get("burner_entity"),
                "flame": cfg.get(CONF_FLAME),
                "dhw": cfg.get(CONF_DHW),
                "modulation": cfg.get(CONF_MODULATION),
                "power": bool(m.has_power),
                "starts": cfg.get(CONF_STARTS),
                "gas": cfg.get(CONF_GAS),
                "volume_flow": cfg.get(CONF_VOLUME_FLOW),
                "flow": cfg.get(CONF_FLOW_TEMP),
                "return": cfg.get(CONF_RETURN_TEMP),
                "outdoor": m.outdoor_source,
                "setpoint": cfg.get(CONF_FLOW_SETPOINT),
                "thermoregulation": cfg.get(CONF_THERMOREG),
                "pressure": cfg.get(CONF_PRESSURE),
                "thermostat": cfg.get(CONF_THERMOSTAT),
                "weather": cfg.get(CONF_WEATHER),
            },
            "source_units": {
                "flow": m.source_unit(CONF_FLOW_TEMP),
                "return": m.source_unit(CONF_RETURN_TEMP),
                "setpoint": m.source_unit(CONF_FLOW_SETPOINT),
                "gas": m.source_unit(CONF_GAS),
                "volume_flow": m.source_unit(CONF_VOLUME_FLOW),
            },
            "timeline": m.timeline(24),
            "demand_timeline": m.demand_timeline(24) if m.has_flame else [],
            "daily": m.daily(30),
            "regression": m.regression(),
            "comfort_points": m.comfort_points() if cfg.get(CONF_THERMOSTAT) else [],
            "comfort": m.comfort() if cfg.get(CONF_THERMOSTAT) else None,
            "heatups": m.heatups[-40:],
            "heatup_model": m.heatup_model(),
            "room": None if (rt := m.room_temp()) is None else round(rt, 2),
            "thermostat_setpoint": m.thermostat_setpoint(),
            "curve_points": m.curve_points() if cfg.get(CONF_FLOW_SETPOINT) else [],
            "curve_fit": m.curve_fit() if cfg.get(CONF_FLOW_SETPOINT) else None,
            "heat_loss": m.heat_loss_data,
            "curve_advice": m.curve_advice_data,
            "entities": entities,
        }
