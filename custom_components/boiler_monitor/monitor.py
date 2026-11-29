"""Core monitoring logic for Boiler Monitor.

Everything stateful lives here. Entities are thin views over this object.
State (cycles + hourly buckets) is persisted with Home Assistant's Store,
so statistics and short-cycle detection survive restarts.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
import math
import os
from statistics import median
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfTemperature
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, State, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util, slugify

from . import comfort as cmf
from .const import (
    CONF_VOLUME_FLOW,
    CONF_BURNER,
    CONF_BURNER_ON_STATE,
    CONF_CSV_LOG,
    CONF_EFFECT_DELAY_MIN,
    CONF_DHW,
    CONF_FLAME,
    CONF_GAS,
    CONF_MODULATION,
    CONF_POWER_MAX,
    CONF_POWER_MIN,
    CONF_STARTS,
    CONF_THERMOREG_STATE,
    MOD_LOW_PCT,
    STATUS_DHW,
    CONF_FLOW_SETPOINT,
    CONF_FLOW_TEMP,
    CONF_INDOOR_TEMPS,
    CONF_MIN_BURN_SECONDS,
    CONF_MIN_RISE,
    CONF_NAME,
    CONF_NOTIFY_SERVICE,
    CONF_OUTDOOR_TEMP,
    CONF_PRESSURE,
    CONF_PRESSURE_MAX,
    CONF_PRESSURE_MIN,
    CONF_RETURN_HOT_MINUTES,
    CONF_RETURN_TEMP,
    CONF_RETURN_THRESHOLD,
    CONF_SEASON_ENTITY,
    CONF_SEASON_STATE,
    CONF_SHORT_CYCLE_MIN,
    CONF_TARGET_ONLY_BURNING,
    CONF_THERMOREG,
    CONF_THERMOSTAT,
    CONF_WEATHER,
    COMFORT_DAYS,
    CYCLE_RETENTION_HOURS,
    DAILY_RETENTION_DAYS,
    DEFAULT_BURNER_ON_STATE,
    DEFAULT_CSV_LOG,
    DEFAULT_EFFECT_DELAY_MIN,
    DEFAULT_MIN_BURN_SECONDS,
    DEFAULT_MIN_RISE,
    DEFAULT_NOTIFY_SERVICE,
    DEFAULT_PRESSURE_MAX,
    DEFAULT_PRESSURE_MIN,
    DEFAULT_RETURN_HOT_MINUTES,
    DEFAULT_RETURN_THRESHOLD,
    DEFAULT_SEASON_STATE,
    DEFAULT_SHORT_CYCLE_MIN,
    DEFAULT_TARGET_ONLY_BURNING,
    DOMAIN,
    EVENT_CONDENSATION_LOST,
    EVENT_CYCLE_END,
    EVENT_INEFFECTIVE,
    EVENT_PRESSURE,
    EVENT_REGULATION,
    MODE_CURVE,
    MODE_FIXED,
    EVENT_SHORT_CYCLE,
    FLAME_INFER_GUARD_S,
    FLAME_NA_FALLBACK_S,
    FLAME_INFER_RISE,
    FLAME_INFER_S,
    MAX_NA_S_PER_HOUR,
    MIN_VALID_FLOW_TARGET,
    SAMPLE_INTERVAL_SECONDS,
    SIGNAL_UPDATE,
    STATUS_DEMAND,
    STATUS_HEATING,
    STATUS_IDLE,
    STATUS_OFF_SEASON,
    STATUS_UNAVAILABLE,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)

FLOW_SETTLE_S = 300  # ignore the first minutes of a burn for flow-vs-target
EFFECT_MIN_DUTY = 0.5  # burner share of the check period needed to judge the heating effect
CURVE_HOURS = 7 * 24
# kWh per unit of a gas meter (natural gas, gross calorific value)
GAS_KWH = {"kwh": 1.0, "wh": 0.001, "mwh": 1000.0, "m³": 10.55, "m3": 10.55, "ft³": 0.2988, "ft3": 0.2988, "ccf": 29.88}
HDD_BASE = 18.0  # °C, base temperature for heating degree-days
# The balance point is only shown when the line really says something:
BP_MIN_DAYS = 4  # complete days in the fit
BP_MIN_BURN_DAYS = 3  # of which days with at least BP_MIN_BURN_H of burn
BP_MIN_BURN_H = 0.25
BP_MIN_R2 = 0.3
BP_RANGE = (0.0, 25.0)  # °C; anything outside is an artefact of a flat line
ALERT_THROTTLE_S = 3600
SAVE_DELAY_S = 600
BAD_STATES = (STATE_UNAVAILABLE, STATE_UNKNOWN, None, "", "none")


def _f(value: Any) -> float | None:
    """Float or None."""
    if value in BAD_STATES:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# Everything inside is °C and bar; sources in other units are converted.
_PRESSURE_TO_BAR = {"bar": 1.0, "mbar": 0.001, "kpa": 0.01, "pa": 1e-5, "hpa": 0.001, "mpa": 10.0, "psi": 0.0689476}


def _to_celsius(v: float | None, unit: str | None) -> float | None:
    if v is None or not unit:
        return v
    u = unit.strip().upper().replace("º", "°")
    if u in ("°F", "F"):
        return (v - 32) * 5 / 9
    if u in ("K",):
        return v - 273.15
    return v


def _to_bar(v: float | None, unit: str | None) -> float | None:
    if v is None or not unit:
        return v
    return v * _PRESSURE_TO_BAR.get(unit.strip().lower(), 1.0)


def _compact(obj: Any, drop_zero: bool = False) -> Any:
    """Smaller store file: floats rounded; with drop_zero, zero counters left out
    (only for hour buckets, which are merged with an empty bucket on load)."""
    if isinstance(obj, dict):
        return {
            k: _compact(v)
            for k, v in obj.items()
            if not (drop_zero and isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0)
        }
    if isinstance(obj, list):
        return [_compact(v) for v in obj]
    if isinstance(obj, float):
        return round(obj, 2)
    return obj


def _r(value: float | None, nd: int = 1) -> float | None:
    return None if value is None else round(value, nd)


def _hour_key(ts: float) -> int:
    return int(ts // 3600 * 3600)


def _new_bucket() -> dict[str, float]:
    return {
        "burn_s": 0.0,  # seconds burner on
        "dem_s": 0.0,  # seconds with heat demand (relay on), sampled
        "na_s": 0.0,  # seconds with the burner entity unavailable/unknown
        "cycles": 0,  # completed cycles (attributed to start hour)
        "short": 0,  # short cycles
        "cond_s": 0.0,  # sampled seconds burning with return <= threshold
        "smp_s": 0.0,  # sampled seconds burning with a valid return reading
        "out_sum": 0.0,
        "out_n": 0,
        "dt_sum": 0.0,  # flow-return while burning
        "dt_n": 0,
        "tgt_sum": 0.0,  # flow target (setpoint); only while burning unless the option is off
        "tgt_n": 0,
        "th_n": 0,  # of those, samples with thermoregulation ON
        "fl_sum": 0.0,  # actual flow while burning (after settle time)
        "fl_n": 0,
        "dev_sum": 0.0,  # flow - target while burning (after settle time)
        "dev_n": 0,
        "p_sum": 0.0,  # pressure, sampled all year
        "p_n": 0,
        "kwh": 0.0,  # heat produced while burning (modulation x power)
        "mod_sum": 0.0,  # modulation % while burning
        "mod_n": 0,
        "mod_low_n": 0,  # of those, samples at or below MOD_LOW_PCT
        "cnt": 0,  # ignitions counted by the boiler's own counter
        "gas": 0.0,  # gas used (unit of the gas entity)
    }


def _add(b: dict[str, float], key: str, val: float) -> None:
    b[key] = b.get(key, 0) + val


def _na_hour(b: dict[str, float]) -> bool:
    """Burner state unknown for too much of this hour to trust its numbers."""
    return b.get("na_s", 0) > MAX_NA_S_PER_HOUR


class BoilerMonitor:
    """Tracks burner cycles and derived statistics for one boiler."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._unsubs: list[CALLBACK_TYPE] = []
        self._effect_unsub: CALLBACK_TYPE | None = None
        self._infer_unsub: CALLBACK_TYPE | None = None
        self._prev_flow: float | None = None
        self._flame_na_since: float | None = None
        self.dhw_active = False
        self._dhw_ended: float | None = None
        # last readings of the boiler counters (gas meter, ignitions)
        self.counters: dict[str, float] = {}

        self.cycles: list[dict[str, Any]] = []
        self.hours: dict[int, dict[str, float]] = {}
        self.last_alert: dict[str, float] = {}

        self.started_at: float = 0.0
        self._last_tick: float = 0.0
        self._burn_accounted_until: float | None = None
        self._return_hot_since: float | None = None

        # Flags / last results
        self.condensation_lost = False
        self.heating_ineffective = False
        self.last_heating_rate: float | None = None
        self.heat_loss_data: dict[str, Any] | None = None
        self.curve_advice_data: dict[str, Any] | None = None
        self.last_rise: float | None = None
        self.season_active = True
        self.burner_on = False  # flame (or the burner entity when no flame entity is set)
        self.demand_on = False  # heat demand: the burner entity
        self.burner_available = True
        # Heat-demand periods [start, end] (same as the cycles without a flame entity)
        self.demands: list[dict[str, Any]] = []
        self.pressure_problem = False
        self.heatups: list[dict[str, Any]] = []
        self._heatup: dict[str, Any] | None = None
        self._last_mode: str | None = None
        self._last_setpoint: float | None = None
        self._stats_cache: dict[str, Any] | None = None
        self._csv_buf: list[str] = []
        self._csv_flushing = False

    # ------------------------------------------------------------------ config
    @property
    def cfg(self) -> dict[str, Any]:
        return {**self.entry.data, **self.entry.options}

    def _opt(self, key: str, default: Any) -> Any:
        val = self.cfg.get(key)
        return default if val in (None, "") else val

    @property
    def name(self) -> str:
        return self.cfg.get(CONF_NAME, "Boiler")

    @property
    def has_flame(self) -> bool:
        return bool(self.cfg.get(CONF_FLAME))

    @property
    def short_cycle_s(self) -> float:
        return float(self._opt(CONF_SHORT_CYCLE_MIN, DEFAULT_SHORT_CYCLE_MIN)) * 60

    @property
    def return_threshold(self) -> float:
        return float(self._opt(CONF_RETURN_THRESHOLD, DEFAULT_RETURN_THRESHOLD))

    @property
    def csv_path(self) -> str:
        return self.hass.config.path(DOMAIN, f"{slugify(self.name)}.csv")

    # --------------------------------------------------------------- lifecycle
    async def async_start(self) -> None:
        data = await self._store.async_load() or {}
        self.cycles = data.get("cycles", [])
        self.hours = {int(k): {**_new_bucket(), **v} for k, v in data.get("hours", {}).items()}
        self.last_alert = data.get("last_alert", {})
        self.heatups = data.get("heatups", [])
        self.demands = data.get("demands", [])
        self.counters = data.get("counters", {})
        self._restore_effect(data.get("effect"))
        last_saved = data.get("saved_at")

        now = dt_util.utcnow().timestamp()
        self.started_at = now
        self._last_tick = now

        # A cycle left open by a crash/restart: close it at the last save time.
        if self.cycles and self.cycles[-1].get("end") is None:
            c = self.cycles[-1]
            c["end"] = max(c["start"], float(last_saved or c["start"]))
            c["partial"] = True
        if self.demands and self.demands[-1].get("end") is None:
            d = self.demands[-1]
            d["end"] = max(d["start"], float(last_saved or d["start"]))
            d["partial"] = True

        self._refresh_season()
        self._refresh_burner(now, initial=True)

        cfg = self.cfg
        watched = [cfg[CONF_BURNER]]
        if cfg.get(CONF_FLAME):
            watched.append(cfg[CONF_FLAME])
        if cfg.get(CONF_DHW):
            watched.append(cfg[CONF_DHW])
        if cfg.get(CONF_SEASON_ENTITY):
            watched.append(cfg[CONF_SEASON_ENTITY])
        self._unsubs.append(
            async_track_state_change_event(self.hass, watched, self._on_state_event)
        )
        regulation = [e for e in (cfg.get(CONF_THERMOREG), cfg.get(CONF_FLOW_SETPOINT)) if e]
        if regulation:
            self._last_mode = self.regulation_mode
            self._last_setpoint = self.flow_target()
            self._unsubs.append(
                async_track_state_change_event(self.hass, regulation, self._on_regulation_event)
            )
        if cfg.get(CONF_PRESSURE):
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, [cfg[CONF_PRESSURE]], self._on_pressure_event
                )
            )
        if cfg.get(CONF_RETURN_TEMP):
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, [cfg[CONF_RETURN_TEMP]], self._on_return_event
                )
            )
        counters = [e for e in (cfg.get(CONF_STARTS), cfg.get(CONF_GAS)) if e]
        if counters:
            self._read_counters(now, init=True)
            self._unsubs.append(
                async_track_state_change_event(self.hass, counters, self._on_counter_event)
            )
        if cfg.get(CONF_FLAME) and cfg.get(CONF_FLOW_TEMP):
            self._prev_flow = self.flow_temp()
            self._unsubs.append(
                async_track_state_change_event(
                    self.hass, [cfg[CONF_FLOW_TEMP]], self._on_flow_event
                )
            )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._on_tick, timedelta(seconds=SAMPLE_INTERVAL_SECONDS)
            )
        )

    async def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._effect_unsub:
            self._effect_unsub()
            self._effect_unsub = None
        if self._infer_unsub:
            self._infer_unsub()
            self._infer_unsub = None
        self._account_burn(dt_util.utcnow().timestamp())
        await self._store.async_save(self._data_to_save())

    def _data_to_save(self) -> dict[str, Any]:
        return {
            "cycles": [_compact(c) for c in self.cycles],
            "hours": {str(k): _compact(v, drop_zero=True) for k, v in self.hours.items()},
            "last_alert": self.last_alert,
            "heatups": self.heatups,
            "demands": self.demands,
            "counters": self.counters,
            "effect": {"rate": self.last_heating_rate, "rise": self.last_rise},
            "saved_at": dt_util.utcnow().timestamp(),
        }

    def _save(self) -> None:
        # The store holds weeks of hourly data (~0.5 MB): writing it every
        # minute wears SD cards. Every 10 min is enough; it is also written
        # when Home Assistant stops, and a crash loses at most 10 min.
        self._store.async_delay_save(self._data_to_save, SAVE_DELAY_S)

    async def async_reset(self) -> None:
        self.cycles = [c for c in self.cycles if c.get("end") is None]
        self.demands = [d for d in self.demands if d.get("end") is None]
        self.hours = {}
        self.last_alert = {}
        self.heatups = []
        self._heatup = None
        self.condensation_lost = self.heating_ineffective = False
        self.last_heating_rate = self.last_rise = None
        await self._store.async_save(self._data_to_save())
        self._notify_entities()

    # ------------------------------------------------------------ state reads
    def _state_val(self, entity_id: str | None) -> float | None:
        if not entity_id:
            return None
        st = self.hass.states.get(entity_id)
        return _f(st.state) if st else None

    def _temp_val(self, entity_id: str | None) -> float | None:
        """A temperature sensor in °C, whatever unit it reports."""
        if not entity_id:
            return None
        st = self.hass.states.get(entity_id)
        if st is None:
            return None
        return _to_celsius(_f(st.state), st.attributes.get("unit_of_measurement"))

    def _ha_temp(self, value: Any) -> float | None:
        """A climate attribute (HA's own unit) in °C."""
        v = _f(value)
        if v is not None and self.hass.config.units.temperature_unit == UnitOfTemperature.FAHRENHEIT:
            v = (v - 32) * 5 / 9
        return v

    def source_unit(self, key: str) -> str | None:
        ent = self.cfg.get(key)
        st = self.hass.states.get(ent) if ent else None
        return st.attributes.get("unit_of_measurement") if st else None

    def flow_temp(self) -> float | None:
        return self._temp_val(self.cfg.get(CONF_FLOW_TEMP))

    def return_temp(self) -> float | None:
        return self._temp_val(self.cfg.get(CONF_RETURN_TEMP))

    @property
    def has_outdoor(self) -> bool:
        return bool(self.cfg.get(CONF_OUTDOOR_TEMP) or self.cfg.get(CONF_WEATHER))

    @property
    def outdoor_source(self) -> str | None:
        """Entity the outdoor temperature comes from: the sensor, else the weather entity."""
        return self.cfg.get(CONF_OUTDOOR_TEMP) or self.cfg.get(CONF_WEATHER) or None

    def outdoor_temp(self) -> float | None:
        if self.cfg.get(CONF_OUTDOOR_TEMP):
            return self._temp_val(self.cfg[CONF_OUTDOOR_TEMP])
        ent = self.cfg.get(CONF_WEATHER)
        st = self.hass.states.get(ent) if ent else None
        if st is None or st.state in BAD_STATES:
            return None
        val = _f(st.attributes.get("temperature"))
        if val is not None and str(st.attributes.get("temperature_unit", "°C")).endswith("F"):
            val = (val - 32) * 5 / 9
        return val

    def indoor_avg(self) -> float | None:
        vals = [
            v
            for v in (self._temp_val(e) for e in self.cfg.get(CONF_INDOOR_TEMPS) or [])
            if v is not None
        ]
        return sum(vals) / len(vals) if vals else None

    def flow_target(self) -> float | None:
        return self._temp_val(self.cfg.get(CONF_FLOW_SETPOINT))

    def modulation(self) -> float | None:
        v = self._state_val(self.cfg.get(CONF_MODULATION))
        return None if v is None else max(0.0, min(100.0, v))

    @property
    def has_power(self) -> bool:
        return bool(self.cfg.get(CONF_MODULATION)) and _f(self.cfg.get(CONF_POWER_MAX)) not in (None, 0.0)

    def heat_power(self) -> float | None:
        """Heat output now in kW: modulation x maximum power, never below the minimum."""
        if not self.has_power:
            return None
        if not self.burner_on:
            return 0.0
        mod = self.modulation()
        if mod is None:
            return None
        pmax = float(self.cfg[CONF_POWER_MAX])
        pmin = _f(self.cfg.get(CONF_POWER_MIN)) or 0.0
        return max(pmin, pmax * mod / 100)

    def _read_counters(self, now: float, init: bool = False) -> None:
        """Add the increase of the boiler's counters to the current hour."""
        for key, ent, field in (("starts", self.cfg.get(CONF_STARTS), "cnt"), ("gas", self.cfg.get(CONF_GAS), "gas")):
            if not ent:
                continue
            v = self._state_val(ent)
            if v is None:
                continue
            last = self.counters.get(key)
            self.counters[key] = v
            if init or last is None:
                continue
            delta = v - last
            # a counter that went down was reset or replaced: start again from here
            if delta > 0:
                _add(self._bucket(now), field, delta)

    @callback
    def _on_counter_event(self, event: Event) -> None:
        self._read_counters(dt_util.utcnow().timestamp())
        self._notify_entities()

    def pressure(self) -> float | None:
        ent = self.cfg.get(CONF_PRESSURE)
        st = self.hass.states.get(ent) if ent else None
        if st is None:
            return None
        return _to_bar(_f(st.state), st.attributes.get("unit_of_measurement"))

    @property
    def regulation_mode(self) -> str | None:
        """weather_compensation / fixed, or None when not configured/unknown."""
        ent = self.cfg.get(CONF_THERMOREG)
        if not ent:
            return None
        st = self.hass.states.get(ent)
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return self._last_mode
        want = str(self._opt(CONF_THERMOREG_STATE, "on") or "on").strip().lower()
        val = st.state.strip().lower()
        on = val == want or (want == "on" and val in ("true", "1", "yes"))
        return MODE_CURVE if on else MODE_FIXED

    def _thermostat(self) -> State | None:
        ent = self.cfg.get(CONF_THERMOSTAT)
        st = self.hass.states.get(ent) if ent else None
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return st

    def thermostat_setpoint(self) -> float | None:
        """Room temperature the thermostat is aiming for (None when off)."""
        st = self._thermostat()
        if st is None or st.state == "off":
            return None
        return self._ha_temp(st.attributes.get("temperature"))

    def room_temp(self) -> float | None:
        """Indoor average, or the thermostat's own reading when no indoor sensors are set."""
        v = self.indoor_avg()
        if v is not None:
            return v
        st = self._thermostat()
        return self._ha_temp(st.attributes.get("current_temperature")) if st else None

    def volume_flow_lph(self) -> float | None:
        entity = self.cfg.get(CONF_VOLUME_FLOW)
        value = self._state_val(entity)
        unit = (self.source_unit(CONF_VOLUME_FLOW) or "").lower().strip()
        if value is None or value < 0:
            return None
        factors = {
            "l/h": 1.0,
            "l/min": 60.0,
            "m³/h": 1000.0,
            "m3/h": 1000.0,
        }
        factor = factors.get(unit)
        return value * factor if factor is not None else None

    def hydraulic_power_kw(self) -> float | None:
        # Approximation for water, not glycol mixtures.
        flow = self.volume_flow_lph()
        delta = self.delta_t()
        if flow is None or delta is None or delta < 0:
            return None
        return flow * delta * 1.163 / 1000

    def delta_t(self) -> float | None:
        f, r = self.flow_temp(), self.return_temp()
        return None if f is None or r is None else f - r

    def _is_burner_on(self, st: State | None) -> bool | None:
        """True/False, or None when unavailable."""
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        on_state = str(self._opt(CONF_BURNER_ON_STATE, DEFAULT_BURNER_ON_STATE)).strip()
        if st.domain == "climate":
            # Climate entities: look at hvac_action (e.g. "heating")
            action = st.attributes.get("hvac_action")
            target = on_state if on_state != "on" else "heating"
            return str(action).lower() == target.lower()
        if on_state[:1] in (">", "<"):
            # numeric source, e.g. ">60" for a smart plug's power in W or ">0" for modulation
            v, thr = _f(st.state), _f(on_state[1:].strip())
            if v is None or thr is None:
                return None
            return v > thr if on_state[0] == ">" else v < thr
        return st.state.lower() == on_state.lower()

    def _refresh_season(self) -> None:
        ent = self.cfg.get(CONF_SEASON_ENTITY)
        if not ent:
            self.season_active = True
            return
        st = self.hass.states.get(ent)
        want = str(self._opt(CONF_SEASON_STATE, DEFAULT_SEASON_STATE)).strip().lower()
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return  # keep last known value
        if st.domain == "climate" and want in ("on", "heat"):
            self.season_active = st.state in ("heat", "auto", "heat_cool")
        else:
            self.season_active = st.state.lower() == want

    # --------------------------------------------------------------- handlers
    @callback
    def _on_state_event(self, event: Event) -> None:
        now = dt_util.utcnow().timestamp()
        if event.data["entity_id"] == self.cfg.get(CONF_SEASON_ENTITY):
            was = self.season_active
            self._refresh_season()
            if was and not self.season_active:
                # Season ended: close an open cycle silently.
                self._close_open_cycle(now, log=False)
                self._end_demand(now)
            elif not was and self.season_active:
                self._refresh_burner(now, initial=True)
        else:
            self._refresh_burner(now)
        self._notify_entities()

    @callback
    def _on_return_event(self, event: Event) -> None:
        now = dt_util.utcnow().timestamp()
        self._check_return_hot(now)
        self._notify_entities()

    @callback
    def _on_regulation_event(self, event: Event) -> None:
        now = dt_util.utcnow().timestamp()
        mode = self.regulation_mode
        target = self.flow_target()
        if mode is not None and mode != self._last_mode:
            self._csv(now, "MODE", extra=f"mode={mode};target={target}")
            self.hass.bus.async_fire(
                EVENT_REGULATION,
                {"entry_id": self.entry.entry_id, "name": self.name, "mode": mode, "target": target},
            )
            self._last_mode = mode
        # In fixed mode the setpoint is a user setting -> log changes.
        # With weather compensation it moves with the outdoor temperature.
        if (
            target is not None
            and self._last_setpoint is not None
            and abs(target - self._last_setpoint) >= 0.5
            and mode != MODE_CURVE
        ):
            self._csv(now, "SETPOINT", extra=f"from={self._last_setpoint};to={target}")
        if target is not None:
            self._last_setpoint = target
        self._notify_entities()

    @callback
    def _on_pressure_event(self, event: Event) -> None:
        self._check_pressure(dt_util.utcnow().timestamp())
        self._notify_entities()

    def _check_pressure(self, now: float) -> None:
        p = self.pressure()
        if p is None:
            return
        lo = float(self._opt(CONF_PRESSURE_MIN, DEFAULT_PRESSURE_MIN))
        hi = float(self._opt(CONF_PRESSURE_MAX, DEFAULT_PRESSURE_MAX))
        if not self.pressure_problem and (p < lo or p > hi):
            self.pressure_problem = True
            kind = "low" if p < lo else "high"
            self._csv(now, "PRESSURE", extra=f"{kind}={p}")
            self.hass.bus.async_fire(
                EVENT_PRESSURE,
                {"entry_id": self.entry.entry_id, "name": self.name, "pressure": p, "kind": kind},
            )
            self._notify(
                "pressure",
                f"⚠️ {self.name}: pressure {'low' if kind == 'low' else 'high'}",
                f"Heating circuit pressure is {p:.2f} bar "
                f"(allowed {lo:.1f}–{hi:.1f} bar).",
            )
        elif self.pressure_problem and lo + 0.05 <= p <= hi - 0.05:
            self.pressure_problem = False

    @callback
    def _on_tick(self, _now: datetime) -> None:
        now = dt_util.utcnow().timestamp()
        dt = min(now - self._last_tick, SAMPLE_INTERVAL_SECONDS * 2)
        self._last_tick = now
        self._sample_pressure(now)
        self._check_pressure(now)
        if not self.burner_available:
            _add(self._bucket(now), "na_s", dt)
        if self.season_active and self.demand_on:
            _add(self._bucket(now), "dem_s", dt)
        if self._flame_na_since is not None and self.burner_available:
            self._refresh_burner(now)  # fall back to the demand once the grace time is over
        if self.season_active:
            self._sample(now, dt)
            self._check_heatup(now)
            self._account_burn(now)
            self._check_return_hot(now)
        self._clear_stale_ineffective(now)
        self._prune(now)
        self._save()
        self._notify_entities()

    # ----------------------------------------------------------- cycle logic
    def _open_cycle(self) -> dict[str, Any] | None:
        if self.cycles and self.cycles[-1].get("end") is None:
            return self.cycles[-1]
        return None

    def _last_closed_cycle(self) -> dict[str, Any] | None:
        for c in reversed(self.cycles):
            if c.get("end") is not None:
                return c
        return None

    def _flame_on(self) -> bool | None:
        ent = self.cfg.get(CONF_FLAME)
        st = self.hass.states.get(ent) if ent else None
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return st.state.lower() in ("on", "true", "1")

    def _dhw_on(self) -> bool | None:
        ent = self.cfg.get(CONF_DHW)
        st = self.hass.states.get(ent) if ent else None
        if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return st.state.lower() in ("on", "true", "1", "heating", "dhw", "hot_water", "hot water")

    def _refresh_burner(self, now: float, initial: bool = False) -> None:
        st = self.hass.states.get(self.cfg[CONF_BURNER])
        demand = self._is_burner_on(st)
        was_available = self.burner_available
        self.burner_available = demand is not None
        if demand is None:
            # We no longer know what the burner does: stop counting. A burn in
            # progress ends here as partial, so only the observed part counts.
            self.burner_on = False
            self.demand_on = False
            self._close_lost_cycle(now)
            self._end_demand(now, lost=True)
            return
        on = demand
        if self.has_flame:
            # Flame without demand is domestic hot water: not heating.
            # Flame entity unavailable (cloud outage): fall back to the demand.
            flame = self._flame_on()
            if flame is None:
                # Unknown flame: no burn at first (the cloud integration is often
                # still loading after a restart); the demand only after a while.
                if self._flame_na_since is None:
                    self._flame_na_since = now
                flame = now - self._flame_na_since >= FLAME_NA_FALLBACK_S
            else:
                self._flame_na_since = None
            on = demand and flame
        dhw = self._dhw_on()
        if dhw:
            # Domestic hot water is not space heating: not a burn, not a cycle.
            on = False
        if self.dhw_active and not dhw:
            self._dhw_ended = now
        self.dhw_active = bool(dhw)
        prev = self.burner_on
        self.burner_on = on
        self.demand_on = demand
        if not self.season_active:
            return
        self._update_demand(now, demand, partial=initial or not was_available)
        if on and self._open_cycle() is None:
            # Coming back already on: the real start was not observed. Right
            # after hot water the flame may simply have stayed on: not a new start.
            after_dhw = self._dhw_ended is not None and now - self._dhw_ended < 60
            self._start_cycle(now, partial=initial or not was_available or after_dhw)
        elif not on and self._open_cycle() is not None and (prev or initial):
            self._stop_cycle(now)

    def _drop_cycle(self, cycle: dict[str, Any]) -> None:
        """Remove a closed cycle and everything it added to the hourly buckets."""
        self.cycles.remove(cycle)
        b = self._bucket(cycle["start"])
        b["cycles"] = max(0, b["cycles"] - 1)
        if cycle.get("short"):
            b["short"] = max(0, b["short"] - 1)
        t, end = cycle["start"], cycle["end"]
        while t < end:
            nxt = min(end, _hour_key(t) + 3600)
            bb = self._bucket(t)
            bb["burn_s"] = max(0.0, bb["burn_s"] - (nxt - t))
            t = nxt

    def _start_cycle(self, now: float, partial: bool = False, inferred: bool = False) -> None:
        last = self._last_closed_cycle()
        if (
            not inferred
            and not partial
            and last is not None
            and last.get("inferred")
            and now - last["end"] < FLAME_INFER_GUARD_S
        ):
            # The flame entity reports, late, the ignition already seen from
            # the flow jump: one burn, not two (and not a short cycle).
            self._drop_cycle(last)
            now = last["start"]
            last = self._last_closed_cycle()
        # Off-time is measured from the *recorded* stop of the previous cycle
        # (persisted), never from last_changed, so a restart cannot fake a
        # short cycle. A cycle whose real start/stop was not observed
        # (partial) is never used.
        off_s: float | None = None
        if not partial and last is not None and not last.get("partial"):
            off_s = now - last["end"]

        short = off_s is not None and off_s < self.short_cycle_s
        cycle = {
            "start": now,
            "end": None,
            "off_s": _r(off_s, 0),
            "short": short,
            "partial": partial,
            "outdoor": _r(self.outdoor_temp()),
            "indoor_start": _r(self.indoor_avg(), 2),
            "ret_start": _r(self.return_temp()),
        }
        if inferred:
            cycle["inferred"] = True
        self.cycles.append(cycle)
        self._burn_accounted_until = now
        b = self._bucket(now)
        b["cycles"] += 1
        if short:
            b["short"] += 1

        self._csv(now, "START", off_min=_r(off_s / 60 if off_s else None), extra="inferred" if inferred else "")
        if short:
            self._alert_short_cycle(off_s or 0)

        # Thermal-effect check. If one is already pending (burner cycling
        # faster than the check delay) keep it, so the rise is measured over
        # the whole heating period instead of being restarted every cycle.
        if (
            self._effect_unsub is None
            and self.cfg.get(CONF_INDOOR_TEMPS)
            and cycle["indoor_start"] is not None
        ):
            delay = float(self._opt(CONF_EFFECT_DELAY_MIN, DEFAULT_EFFECT_DELAY_MIN)) * 60
            self._effect_unsub = async_call_later(
                self.hass, delay, self._make_effect_check(cycle, now)
            )
        self._save()

    def _stop_cycle(self, now: float) -> None:
        cycle = self._open_cycle()
        if cycle is None:
            return
        self._account_burn(now)
        burn_s = now - cycle["start"]
        min_burn = float(self._opt(CONF_MIN_BURN_SECONDS, DEFAULT_MIN_BURN_SECONDS))
        if burn_s < min_burn and not cycle.get("partial"):
            # Relay glitch: drop it entirely so it does not distort statistics.
            self.cycles.pop()
            b = self._bucket(cycle["start"])
            b["cycles"] = max(0, b["cycles"] - 1)
            if cycle.get("short"):
                b["short"] = max(0, b["short"] - 1)
            b["burn_s"] = max(0.0, b["burn_s"] - burn_s)
            self._burn_accounted_until = None
            return
        cycle["end"] = now
        cycle["ret_end"] = _r(self.return_temp())
        cycle["flow_end"] = _r(self.flow_temp())
        cycle["indoor_end"] = _r(self.indoor_avg(), 2)
        self._burn_accounted_until = None
        self._csv(now, "STOP", burn_min=_r(burn_s / 60))
        self.hass.bus.async_fire(
            EVENT_CYCLE_END,
            {
                "entry_id": self.entry.entry_id,
                "name": self.name,
                "burn_minutes": round(burn_s / 60, 1),
                "off_minutes_before": _r((cycle.get("off_s") or 0) / 60)
                if cycle.get("off_s") is not None
                else None,
                "short_cycle": cycle.get("short", False),
                "outdoor": cycle.get("outdoor"),
            },
        )
        self._save()

    def _close_open_cycle(self, now: float, log: bool = True) -> None:
        if self._open_cycle() is not None:
            if log:
                self._stop_cycle(now)
            else:
                self._account_burn(now)
                self._open_cycle()["end"] = now  # type: ignore[index]
                self._burn_accounted_until = None

    def _close_lost_cycle(self, now: float) -> None:
        """Burner entity became unavailable mid-burn: close the cycle as partial."""
        cycle = self._open_cycle()
        if cycle is None:
            return
        self._account_burn(now)
        cycle["end"] = now
        # Partial: the real stop was not observed, so it is not used for the
        # average burn time nor for the off-time of the next cycle.
        cycle["partial"] = True
        self._burn_accounted_until = None
        self._csv(now, "UNAVAILABLE", burn_min=_r((now - cycle["start"]) / 60))
        self._save()

    # ----------------------------------------------------------- heat demand
    def _open_demand(self) -> dict[str, Any] | None:
        if self.demands and self.demands[-1].get("end") is None:
            return self.demands[-1]
        return None

    def _update_demand(self, now: float, demand: bool, partial: bool) -> None:
        seg = self._open_demand()
        if demand and seg is None:
            last = next((d for d in reversed(self.demands) if d.get("end") is not None), None)
            off_s: float | None = None
            if not partial and last is not None and not last.get("partial"):
                off_s = now - last["end"]
            elif not partial and last is None:
                off_s = now - self.started_at  # no demand since HA started
            self.demands.append({"start": now, "end": None, "partial": partial})
            # Heat-up is about the house: measured from demand start to the setpoint,
            # whatever the flame does in between.
            self._maybe_open_heatup(now, off_s)
        elif not demand and seg is not None:
            self._end_demand(now)

    def _end_demand(self, now: float, lost: bool = False) -> None:
        seg = self._open_demand()
        if seg is None:
            return
        min_burn = float(self._opt(CONF_MIN_BURN_SECONDS, DEFAULT_MIN_BURN_SECONDS))
        if not lost and not seg.get("partial") and now - seg["start"] < min_burn:
            self.demands.pop()  # relay glitch
            if self._heatup and self._heatup["start"] == seg["start"]:
                self._heatup = None
            return
        seg["end"] = now
        if lost:
            seg["partial"] = True
        self._close_heatup(now)

    def _burn_in_demand(self, start: float, end: float) -> tuple[float, int]:
        """Flame seconds and ignitions inside the heat-demand periods (ignores
        cycles recorded before a flame entity was set, i.e. relay time)."""
        segs = [
            (max(d["start"], start), min(d["end"] if d.get("end") is not None else end, end))
            for d in self.demands
        ]
        segs = [(a, b) for a, b in segs if b > a]
        secs, starts = 0.0, 0
        for c in self.cycles:
            c_end = c["end"] if c.get("end") is not None else end
            for a, b in segs:
                secs += max(0.0, min(c_end, b) - max(c["start"], a))
                if a <= c["start"] < b and not c.get("partial"):
                    starts += 1
        return secs, starts

    def _in_one_demand(self, start: float, end: float) -> bool:
        now = dt_util.utcnow().timestamp()
        return any(d["start"] <= start and end <= (d["end"] if d.get("end") is not None else now) for d in self.demands)

    def _demand_seconds(self, start: float, end: float) -> float:
        total = 0.0
        for d in self.demands:
            d_end = d["end"] if d.get("end") is not None else end
            total += max(0.0, min(d_end, end) - max(d["start"], start))
        return total

    @callback
    def _on_flow_event(self, event: Event) -> None:
        """A flow jump with demand and no reported flame = an ignition the cloud missed."""
        new = event.data.get("new_state")
        val = _f(new.state) if new else None
        prev = self._prev_flow
        if val is not None:
            self._prev_flow = val
        if val is None or prev is None or val - prev < FLAME_INFER_RISE:
            return
        if self._infer_unsub is not None:
            return
        t_event = dt_util.utcnow().timestamp()
        # Give the flame entity a moment: it often updates in the same poll.
        self._infer_unsub = async_call_later(self.hass, 10, self._make_infer(t_event))

    def _make_infer(self, t_event: float) -> Callable:
        @callback
        def _infer(_now: datetime) -> None:
            self._infer_unsub = None
            if not (self.season_active and self.demand_on and self.burner_available) or self.dhw_active:
                return
            if self.burner_on or self._open_cycle() is not None:
                return
            last = self._last_closed_cycle()
            if last is not None and t_event - last["end"] < FLAME_INFER_GUARD_S:
                return  # the jump belongs to the flame that was just reported
            start = t_event - FLAME_INFER_S
            seg = self._open_demand()
            if seg is not None:
                start = max(start, seg["start"])
            if last is not None:
                start = max(start, last["end"] + 1)
            if t_event - start < 1:
                return
            self._start_cycle(start, inferred=True)
            self._stop_cycle(t_event)
            self._notify_entities()

        return _infer

    def _restore_effect(self, saved: dict[str, Any] | None) -> None:
        """Last measured room warming rate, so a restart does not blank it."""
        if saved and saved.get("rate") is not None:
            self.last_heating_rate = saved["rate"]
            self.last_rise = saved.get("rise")
            return
        # stores written before 1.9.1: take it from the last checked cycle
        delay_h = float(self._opt(CONF_EFFECT_DELAY_MIN, DEFAULT_EFFECT_DELAY_MIN)) / 60
        for c in reversed(self.cycles):
            if c.get("rate") is not None or c.get("rise") is not None:
                self.last_rise = c.get("rise")
                self.last_heating_rate = c.get("rate")
                if self.last_heating_rate is None and delay_h > 0:
                    self.last_heating_rate = round(c["rise"] / delay_h, 2)
                return

    def _make_effect_check(self, cycle: dict[str, Any], started: float) -> Callable:
        @callback
        def _check(_now: datetime) -> None:
            self._effect_unsub = None
            if not self.season_active:
                return
            now = dt_util.utcnow().timestamp()
            cur = self.indoor_avg()
            start = cycle.get("indoor_start")
            if cur is None or start is None:
                return
            rise = cur - start
            hours = max((now - started) / 3600, 1e-6)
            self.last_rise = round(rise, 2)
            self.last_heating_rate = round(rise / hours, 2)
            cycle["rise"] = self.last_rise
            cycle["rate"] = self.last_heating_rate
            self._save()
            min_rise = float(self._opt(CONF_MIN_RISE, DEFAULT_MIN_RISE))
            # Only a burner that kept running says something about the rooms.
            # A short burn in mild weather, or rooms already at the setpoint,
            # is the thermostat being satisfied, not heating without effect.
            # Heat demand, not flame: a modulating boiler may fire only part of the time.
            duty = self._demand_seconds(started, now) / max(now - started, 1.0)
            sp = self.thermostat_setpoint()
            if duty < EFFECT_MIN_DUTY or (sp is not None and cur >= sp):
                self._notify_entities()
                return
            was = self.heating_ineffective
            self.heating_ineffective = rise < min_rise
            if self.heating_ineffective and not was:
                self._csv(now, "INEFFECTIVE", extra=f"rise={rise:.2f}")
                self.hass.bus.async_fire(
                    EVENT_INEFFECTIVE,
                    {"entry_id": self.entry.entry_id, "name": self.name, "rise": round(rise, 2)},
                )
                self._notify(
                    "ineffective",
                    f"⚠️ {self.name}: heating without effect",
                    f"Since the burner started {round((now - started) / 60)} min ago, "
                    f"the rooms rose only {rise:.2f}°C (expected ≥ {min_rise}°C).",
                )
            self._notify_entities()

        return _check

    def _burn_seconds(self, start: float, end: float) -> float:
        """Burner-on time between two moments, from the recorded cycles."""
        total = 0.0
        for c in self.cycles:
            c_end = c["end"] if c.get("end") is not None else end
            total += max(0.0, min(c_end, end) - max(c["start"], start))
        return total

    def _clear_stale_ineffective(self, now: float) -> None:
        """No burn for a whole check period: there is no heating left to judge."""
        if not self.heating_ineffective or self._open_cycle() is not None:
            return
        last = self._last_closed_cycle()
        delay = float(self._opt(CONF_EFFECT_DELAY_MIN, DEFAULT_EFFECT_DELAY_MIN)) * 60
        if last is None or now - last["end"] >= delay:
            self.heating_ineffective = False

    def _check_return_hot(self, now: float) -> None:
        if not self.season_active:
            return
        ret = self.return_temp()
        thr = self.return_threshold
        if ret is None:
            return
        if ret > thr and self.burner_on:
            if self._return_hot_since is None:
                self._return_hot_since = now
            dur = float(self._opt(CONF_RETURN_HOT_MINUTES, DEFAULT_RETURN_HOT_MINUTES)) * 60
            if not self.condensation_lost and now - self._return_hot_since >= dur:
                self.condensation_lost = True
                self._csv(now, "RETURN_HOT")
                self.hass.bus.async_fire(
                    EVENT_CONDENSATION_LOST,
                    {"entry_id": self.entry.entry_id, "name": self.name, "return": ret},
                )
                self._notify(
                    "return_hot",
                    f"⚠️ {self.name}: condensation lost",
                    f"Return is {ret:.1f}°C, above {thr:.0f}°C for "
                    f"{round((now - self._return_hot_since) / 60)} min. "
                    "Curve may be too steep or flow restricted.",
                )
        elif ret < thr - 1 or not self.burner_on:
            # 1°C hysteresis before clearing
            self._return_hot_since = None
            self.condensation_lost = False

    def _alert_short_cycle(self, off_s: float) -> None:
        now = dt_util.utcnow().timestamp()
        self.hass.bus.async_fire(
            EVENT_SHORT_CYCLE,
            {"entry_id": self.entry.entry_id, "name": self.name, "off_minutes": round(off_s / 60, 1)},
        )
        self._csv(now, "SHORT_CYCLE", off_min=round(off_s / 60, 1))
        n1h = sum(1 for c in self.cycles if c.get("short") and c["start"] >= now - 3600)
        self._notify(
            "short_cycle",
            f"⚠️ {self.name}: short-cycling",
            f"Burner restarted after only {off_s / 60:.1f} min off "
            f"(threshold {self.short_cycle_s / 60:.0f} min). "
            f"{n1h} short cycle(s) in the last hour.",
        )

    # ------------------------------------------------------- bucket helpers
    def _bucket(self, ts: float) -> dict[str, float]:
        key = _hour_key(ts)
        if key not in self.hours:
            self.hours[key] = _new_bucket()
        return self.hours[key]

    def _account_burn(self, now: float) -> None:
        """Add burn time since last accounting, split across hour buckets."""
        if self._burn_accounted_until is None or self._open_cycle() is None:
            return
        t = self._burn_accounted_until
        while t < now:
            nxt = min(now, _hour_key(t) + 3600)
            self._bucket(t)["burn_s"] += nxt - t
            t = nxt
        self._burn_accounted_until = now

    def _sample(self, now: float, dt: float) -> None:
        b = self._bucket(now)
        out = self.outdoor_temp()
        if out is not None:
            _add(b, "out_sum", out)
            _add(b, "out_n", 1)
        burning = self.burner_on and self._open_cycle() is not None
        if burning:
            mod = self.modulation()
            if mod is not None:
                _add(b, "mod_sum", mod)
                _add(b, "mod_n", 1)
                if mod <= MOD_LOW_PCT:
                    _add(b, "mod_low_n", 1)
            pw = self.heat_power()
            if pw:
                _add(b, "kwh", pw * dt / 3600)
            ret = self.return_temp()
            if ret is not None:
                b["smp_s"] = b.get("smp_s", 0.0) + dt
                if ret <= self.return_threshold:
                    b["cond_s"] = b.get("cond_s", 0.0) + dt
                # Highest return seen while burning (diagnostics; max, not sum)
                b["ret_max"] = max(b.get("ret_max", ret), ret)
            d = self.delta_t()
            if d is not None:
                _add(b, "dt_sum", d)
                _add(b, "dt_n", 1)
            cyc = self._open_cycle()
            flow, target = self.flow_temp(), self.flow_target()
            if flow is not None and cyc is not None and now - cyc["start"] >= FLOW_SETTLE_S:
                _add(b, "fl_sum", flow)
                _add(b, "fl_n", 1)
                if target is not None:
                    _add(b, "dev_sum", flow - target)
                    _add(b, "dev_n", 1)
        room = self.room_temp()
        if room is not None:
            _add(b, "in_sum", room)
            _add(b, "in_n", 1)
        sp = self.thermostat_setpoint()
        if sp is not None:
            _add(b, "sp_sum", sp)
            _add(b, "sp_n", 1)
            b["sp_min"] = min(b.get("sp_min", sp), sp)
            b["sp_max"] = max(b.get("sp_max", sp), sp)
        # Some boilers report 0 / the minimum / a frozen value while idle,
        # which would bend the fitted curve.
        target = self.flow_target()
        only_burning = self._opt(CONF_TARGET_ONLY_BURNING, DEFAULT_TARGET_ONLY_BURNING)
        if (
            target is not None
            and target >= MIN_VALID_FLOW_TARGET
            and (burning or not only_burning)
        ):
            _add(b, "tgt_sum", target)
            _add(b, "tgt_n", 1)
            if self.regulation_mode == MODE_CURVE:
                _add(b, "th_n", 1)

    # ------------------------------------------------------------- heat-up
    def _maybe_open_heatup(self, now: float, off_s: float | None) -> None:
        """Start measuring how fast the house warms up (after a long pause)."""
        if self._heatup is not None or off_s is None or off_s < cmf.HEATUP_MIN_OFF_S:
            return
        room = self.room_temp()
        if room is None:
            return
        sp = self.thermostat_setpoint()
        if sp is not None and sp - room < cmf.HEATUP_MIN_GAP:
            return
        self._heatup = {"start": now, "in0": round(room, 2), "sp": sp, "out": _r(self.outdoor_temp())}

    def _check_heatup(self, now: float) -> None:
        ev = self._heatup
        if ev is None:
            return
        room = self.room_temp()
        if ev["sp"] is not None and room is not None and room >= ev["sp"] - 0.1:
            self._close_heatup(now)
        elif now - ev["start"] > cmf.HEATUP_MAX_S:
            self._close_heatup(now)

    def _close_heatup(self, now: float) -> None:
        ev, self._heatup = self._heatup, None
        if ev is None:
            return
        room = self.room_temp()
        if room is None:
            return
        rise = room - ev["in0"]
        dur = now - ev["start"]
        if rise < cmf.HEATUP_MIN_RISE or dur < cmf.HEATUP_MIN_S:
            return
        minutes = dur / 60
        self.heatups.append(
            {
                "ts": int(ev["start"]),
                "end": int(now),
                "out": ev["out"],
                "in0": ev["in0"],
                "in1": round(room, 2),
                "sp": ev["sp"],
                "rise": round(rise, 2),
                "minutes": round(minutes, 1),
                "rate": round(minutes / rise, 1),
            }
        )
        cut = now - 60 * 86400
        self.heatups = [e for e in self.heatups if e["ts"] >= cut][-cmf.HEATUP_KEEP :]
        self._csv(now, "HEATUP", extra=f"rise={rise:.2f};min={minutes:.0f};rate={minutes / rise:.1f}")
        self._save()

    def heatup_model(self) -> dict[str, Any] | None:
        return cmf.heatup_model(self.heatups)

    async def async_estimate_preheat(self, target: float | None, at: datetime | None) -> dict[str, Any]:
        """When to start heating to reach `target` °C at time `at`."""
        now = dt_util.now()
        if target is None:
            target = self.thermostat_setpoint()
        room = self.room_temp()
        model = self.heatup_model()
        outdoor = self.outdoor_temp()
        source = "now"
        if at is not None and self.cfg.get(CONF_WEATHER):
            fc = await self._forecast_temp(at)
            if fc is not None:
                outdoor, source = fc, "forecast"
        minutes = cmf.preheat_minutes(model, room, target, outdoor)
        res: dict[str, Any] = {
            "target": target,
            "indoor": None if room is None else round(room, 2),
            "outdoor": outdoor,
            "outdoor_source": source,
            "rate_min_per_degree": cmf.heatup_rate(model, outdoor),
            "minutes": minutes,
            "events": model["n"] if model else 0,
        }
        if at is not None and minutes is not None:
            start = at - timedelta(minutes=minutes)
            res["at"] = at.isoformat()
            res["start_at"] = start.isoformat()
            res["start_now"] = start <= now
        return res

    async def _forecast_temp(self, at: datetime) -> float | None:
        ent = self.cfg.get(CONF_WEATHER)
        try:
            resp = await self.hass.services.async_call(
                "weather", "get_forecasts", {"entity_id": ent, "type": "hourly"},
                blocking=True, return_response=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("%s: hourly forecast not available: %s", self.name, err)
            return None
        items = (resp or {}).get(ent, {}).get("forecast") or []
        best, best_d = None, None
        for it in items:
            t = dt_util.parse_datetime(str(it.get("datetime", "")))
            temp = _f(it.get("temperature"))
            if t is None or temp is None:
                continue
            d = abs((t - at).total_seconds())
            if best_d is None or d < best_d:
                best, best_d = temp, d
        return best if best_d is not None and best_d <= 3 * 3600 else None

    # ------------------------------------------------------------- comfort
    def comfort_points(self) -> list[list[Any]]:
        now = dt_util.utcnow().timestamp()
        return cmf.comfort_points(self.hours, now - COMFORT_DAYS * 86400, MAX_NA_S_PER_HOUR)

    def comfort(self) -> dict[str, Any]:
        return cmf.comfort_verdict(self.comfort_points())

    def _sample_pressure(self, now: float) -> None:
        p = self.pressure()
        if p is not None:
            b = self._bucket(now)
            _add(b, "p_sum", p)
            _add(b, "p_n", 1)

    def _prune(self, now: float) -> None:
        cut_c = now - CYCLE_RETENTION_HOURS * 3600
        if self.cycles and self.cycles[0]["start"] < cut_c:
            self.cycles = [c for c in self.cycles if c["start"] >= cut_c or c.get("end") is None]
        if self.demands and self.demands[0]["start"] < cut_c:
            self.demands = [d for d in self.demands if d["start"] >= cut_c or d.get("end") is None]
        cut_h = now - DAILY_RETENTION_DAYS * 86400
        for k in [k for k in self.hours if k < cut_h]:
            del self.hours[k]

    # ------------------------------------------------------------- flags
    @property
    def short_cycling(self) -> bool:
        now = dt_util.utcnow().timestamp()
        return any(c.get("short") and c["start"] >= now - 3600 for c in self.cycles)

    # ----------------------------------------------------------- statistics
    @property
    def status(self) -> str:
        if not self.burner_available:
            return STATUS_UNAVAILABLE
        if not self.season_active:
            return STATUS_OFF_SEASON
        if self.burner_on:
            return STATUS_HEATING
        if self.dhw_active:
            return STATUS_DHW
        if self.has_flame and self.demand_on:
            return STATUS_DEMAND
        return STATUS_IDLE

    def _window_cycles(self, now: float, seconds: float) -> list[dict[str, Any]]:
        return [c for c in self.cycles if c["start"] >= now - seconds]

    def _sum_hours(self, start: float, end: float, field: str) -> float:
        return sum(v.get(field, 0) for k, v in self.hours.items() if start <= k < end)

    def _comfort_stats(self, now: float) -> dict[str, Any]:
        pts = self.comfort_points()
        recent = [p[1] for p in pts if p[4] >= _hour_key(now) - 23 * 3600]
        verdict = cmf.comfort_verdict(pts)
        model = self.heatup_model()
        out = self.outdoor_temp()
        return {
            "comfort_verdict": verdict["verdict"],
            "comfort_confidence": verdict.get("confidence"),
            "comfort_gap_24h": round(sum(recent) / len(recent), 2) if recent else None,
            "heatup_rate": cmf.heatup_rate(model, out),
            "preheat_minutes": cmf.preheat_minutes(model, self.room_temp(), self.thermostat_setpoint(), out),
            "thermostat_setpoint": self.thermostat_setpoint(),
        }

    def _avg_hours(self, start: float, end: float, sum_f: str, n_f: str) -> float | None:
        n = self._sum_hours(start, end, n_f)
        return _r(self._sum_hours(start, end, sum_f) / n) if n else None

    def curve_points(self, hours: int = CURVE_HOURS) -> list[list[Any]]:
        """Per hour: [outdoor avg, target avg, actual flow avg (burning) | None, mode 1=curve 0=fixed, hour start ts]."""
        now = dt_util.utcnow().timestamp()
        out = []
        for k in sorted(self.hours):
            if k < now - hours * 3600:
                continue
            v = self.hours[k]
            if not v.get("tgt_n") or not v.get("out_n") or _na_hour(v):
                continue
            out.append(
                [
                    round(v["out_sum"] / v["out_n"], 1),
                    round(v["tgt_sum"] / v["tgt_n"], 1),
                    round(v["fl_sum"] / v["fl_n"], 1) if v.get("fl_n") else None,
                    1 if v.get("th_n", 0) * 2 >= v["tgt_n"] else 0,
                    k,  # hour start (epoch seconds, UTC)
                ]
            )
        return out

    def curve_fit(self) -> dict[str, float] | None:
        """Linear fit target = a + b*outdoor over weather-compensated hours."""
        pts = [(p[0], p[1]) for p in self.curve_points() if p[3] == 1]
        if len(pts) < 6:
            return None
        n = len(pts)
        mx = sum(p[0] for p in pts) / n
        my = sum(p[1] for p in pts) / n
        sxx = sum((p[0] - mx) ** 2 for p in pts)
        if max(p[0] for p in pts) - min(p[0] for p in pts) < 3:
            return None  # outdoor range too narrow for a meaningful slope
        sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
        b = sxy / sxx
        a = my - b * mx
        syy = sum((p[1] - my) ** 2 for p in pts)
        return {
            "slope": round(-b, 2),  # °C of flow per °C colder outside (positive)
            "intercept": round(a, 2),
            "raw_slope": round(b, 3),
            "at_0": round(a, 1),
            "at_minus_10": round(a - 10 * b, 1),
            "r2": round((sxy * sxy) / (sxx * syy), 2) if syy > 0 else 1.0,
            "n": n,
        }

    def pressure_change(self) -> float | None:
        """Mean of the last 24 h minus mean of the oldest day in the last 7 days."""
        now = dt_util.utcnow().timestamp()
        keys = sorted(k for k, v in self.hours.items() if v.get("p_n") and k >= now - 7 * 86400)
        if not keys or keys[-1] - keys[0] < 2 * 86400:
            return None
        def mean(ks: list[int]) -> float | None:
            n = sum(self.hours[k]["p_n"] for k in ks)
            return sum(self.hours[k]["p_sum"] for k in ks) / n if n else None
        old = mean([k for k in keys if k < keys[0] + 86400])
        new = mean([k for k in keys if k >= now - 86400])
        return None if old is None or new is None else round(new - old, 2)

    def _max_hours(self, start: float, end: float, field: str) -> float | None:
        vals = [v[field] for k, v in self.hours.items() if start <= k < end and field in v]
        return max(vals) if vals else None

    def stats(self) -> dict[str, Any]:
        """All derived statistics (cached until the next update signal)."""
        if self._stats_cache is None:
            self._stats_cache = self._compute_stats()
        return self._stats_cache

    def _compute_stats(self) -> dict[str, Any]:
        now = dt_util.utcnow().timestamp()
        self._account_burn(now)
        day = 86400
        win = self._window_cycles(now, day)
        closed = [c for c in win if c.get("end") is not None]
        burns = [c["end"] - c["start"] for c in closed if not c.get("partial")]
        offs = [c["off_s"] for c in win if c.get("off_s") is not None]
        if self.has_flame and self.demands:
            # Pauses the boiler makes while the thermostat still asks for heat;
            # the night without demand is not a pause between burns.
            offs = [c["off_s"] for c in win if c.get("off_s") is not None and self._in_one_demand(c["start"] - c["off_s"], c["start"])]

        h_start = _hour_key(now) - 23 * 3600
        burn_24 = self._sum_hours(h_start, now + 1, "burn_s")
        smp = self._sum_hours(h_start, now + 1, "smp_s")
        cond = self._sum_hours(h_start, now + 1, "cond_s")
        span = now - max(h_start, self.earliest_ts() or h_start)

        today_start = dt_util.start_of_local_day().timestamp()
        today = [c for c in self.cycles if c["start"] >= today_start]
        open_c = self._open_cycle()
        last = self._last_closed_cycle()

        reg = self.regression()
        hdd = self.burn_per_hdd(7)
        dem_24 = self._demand_seconds(now - day, now)
        flame_24, n_starts = self._burn_in_demand(now - day, now)

        return {
            "cycles_today": len(today),
            "short_cycles_today": sum(1 for c in today if c.get("short")),
            "cycles_24h": len(win),
            "cycles_per_hour": _r(len(win) / max(min(span, day) / 3600, 1), 2),
            # medians: one long burn or the pause over night must not dominate
            "avg_burn_min": _r(median(burns) / 60) if burns else None,
            "avg_off_min": _r(median(offs) / 60) if offs else None,
            "duty_cycle": _r(100 * burn_24 / max(min(span, day), 60)),
            "burn_hours_today": round(
                self._sum_hours(_hour_key(today_start), now + 1, "burn_s") / 3600, 2
            ),
            "last_burn_min": _r((last["end"] - last["start"]) / 60) if last else None,
            "current_burn_min": _r((now - open_c["start"]) / 60) if open_c else None,
            "condensing_ratio": _r(100 * cond / smp) if smp >= 300 else None,
            "condensing_minutes": round(cond / 60),
            "flow_target": _r(self.flow_target()),
            "flow_deviation": self._avg_hours(h_start, now + 1, "dev_sum", "dev_n"),
            "regulation_mode": self.regulation_mode,
            "curve_slope": (cf := self.curve_fit()) and cf.get("slope"),
            "pressure": _r(self.pressure(), 2),
            "pressure_change_7d": self.pressure_change(),
            **self._comfort_stats(now),
            "burning_sampled_minutes": round(smp / 60),
            "return_max_24h": _r(self._max_hours(h_start, now + 1, "ret_max")),
            "delta_t": _r(self.delta_t()),
            "heating_rate": self.last_heating_rate,
            "balance_point": reg.get("balance_point") if reg else None,
            "demand_hours_today": round(self._demand_seconds(today_start, now) / 3600, 2),
            "flame_share": _r(min(100.0, 100 * flame_24 / dem_24))
            if dem_24 >= 600
            else None,
            "starts_per_demand_hour": _r(n_starts / (dem_24 / 3600), 1) if dem_24 >= 1800 else None,
            "inferred_starts_24h": sum(1 for c in win if c.get("inferred")),
            "burn_per_hdd": hdd,
            **self._extra_stats(now, h_start, today_start),
        }

    def _extra_stats(self, now: float, h_start: float, today_start: float) -> dict[str, Any]:
        """Statistics from the optional sources: modulation / power, counters, gas."""
        out: dict[str, Any] = {}
        if self.cfg.get(CONF_MODULATION):
            n = self._sum_hours(h_start, now + 1, "mod_n")
            out["modulation"] = _r(self.modulation(), 0)
            out["modulation_avg_24h"] = _r(self._sum_hours(h_start, now + 1, "mod_sum") / n, 0) if n else None
            out["modulation_low_24h"] = _r(100 * self._sum_hours(h_start, now + 1, "mod_low_n") / n, 0) if n else None
        if self.has_power:
            out["heat_power_kw"] = _r(self.heat_power(), 1)
            out["energy_today_kwh"] = round(self._sum_hours(_hour_key(today_start), now + 1, "kwh"), 2)
            out["energy_per_hdd"] = self.burn_per_hdd(7, "kwh")
        if self.cfg.get(CONF_STARTS):
            c24 = self._sum_hours(h_start, now + 1, "cnt")
            dem = self._demand_seconds(now - 86400, now)
            out["boiler_starts_today"] = int(self._sum_hours(_hour_key(today_start), now + 1, "cnt"))
            out["boiler_starts_24h"] = int(c24)
            # per hour of heat demand when it is known, else per hour of the day
            out["boiler_starts_per_hour"] = _r(c24 / (dem / 3600), 1) if dem >= 1800 else _r(c24 / 24, 2)
        if self.cfg.get(CONF_GAS):
            out["gas_today"] = round(self._sum_hours(_hour_key(today_start), now + 1, "gas"), 3)
            out["gas_per_hdd"] = self.burn_per_hdd(7, "gas")
        if self.cfg.get(CONF_VOLUME_FLOW):
            out["volume_flow_lph"] = _r(self.volume_flow_lph(), 1)
            out["hydraulic_power_kw"] = _r(self.hydraulic_power_kw(), 2)
        self.heat_loss_data = self.heat_loss()
        out["heat_loss_w_per_k"] = (self.heat_loss_data or {}).get("w_per_k")
        self.curve_advice_data = self.curve_advice()
        rec = (self.curve_advice_data or {}).get("recommended") or {}
        out["recommended_flow_at_0"] = rec.get("at_0")
        out["recommended_curve_slope"] = (
            rec.get("slope") if (self.curve_advice_data or {}).get("slope_known") else None
        )
        return out

    # ------------------------------------------------------------- heat loss
    @property
    def energy_source(self) -> str | None:
        """Where a day's heat in kWh comes from: measured power, or the gas meter."""
        if self.has_power:
            return "power"
        if self.cfg.get(CONF_GAS) and self._gas_kwh_factor() is not None:
            return "gas"
        return None

    def _gas_kwh_factor(self) -> float | None:
        return GAS_KWH.get(str(self.source_unit(CONF_GAS) or "").strip().lower())

    def heat_loss(self) -> dict[str, Any] | None:
        """House heat loss in W per °C of indoor-outdoor difference."""
        src = self.energy_source
        if src is None or not self.cfg.get(CONF_INDOOR_TEMPS):
            return None
        field = "kwh" if src == "power" else "gas"
        factor = 1.0 if src == "power" else self._gas_kwh_factor() or 0.0
        days = [
            {"kwh": d[field] * factor, "indoor": d.get("indoor"), "outdoor": d["outdoor"]}
            for d in self._complete_days(30)
            if self._measured(d, field)
        ]
        res = cmf.heat_loss(days)
        if res is not None:
            res["source"] = src
        return res

    # ------------------------------------------------------------- curve advice
    def curve_advice(self) -> dict[str, Any] | None:
        """Flow temperatures that would keep the rooms at the thermostat setting."""
        if not (self.cfg.get(CONF_FLOW_TEMP) and self.cfg.get(CONF_THERMOSTAT)):
            return None
        pts = []
        for p in self.comfort_points():  # [out, gap, duty, short, ts, indoor, setpoint]
            v = self.hours.get(p[4])
            if not v or not v.get("fl_n"):
                continue
            pts.append(
                {
                    "out": p[0],
                    "room": p[5],
                    "sp": p[6],
                    "duty": p[2],
                    "flow": v["fl_sum"] / v["fl_n"],
                    "dt": v["dt_sum"] / v["dt_n"] if v.get("dt_n") else None,
                    "now": v["tgt_sum"] / v["tgt_n"] if v.get("tgt_n") else None,
                }
            )
        return cmf.curve_advice(pts)

    def earliest_ts(self) -> float | None:
        cands = []
        if self.hours:
            cands.append(min(self.hours))
        if self.cycles:
            cands.append(self.cycles[0]["start"])
        return min(cands) if cands else None

    def daily(self, days: int = 30) -> list[dict[str, Any]]:
        """Per local day aggregates (oldest first)."""
        agg: dict[str, dict[str, float]] = {}
        for k, v in self.hours.items():
            d = dt_util.as_local(dt_util.utc_from_timestamp(k)).date().isoformat()
            a = agg.setdefault(d, {**_new_bucket(), "ok_n": 0})
            for f in _new_bucket():
                a[f] += v.get(f, 0)
            a["in_sum"] = a.get("in_sum", 0) + v.get("in_sum", 0)
            a["in_n"] = a.get("in_n", 0) + v.get("in_n", 0)
            if not _na_hour(v):
                a["ok_n"] += v.get("out_n", 0)
        out = []
        for d in sorted(agg)[-days:]:
            a = agg[d]
            out.append(
                {
                    "date": d,
                    "burn_h": round(a["burn_s"] / 3600, 2),
                    "demand_h": round(a["dem_s"] / 3600, 2),
                    "kwh": round(a["kwh"], 2),
                    "gas": round(a["gas"], 3),
                    "starts": int(a["cnt"]),
                    "cycles": int(a["cycles"]),
                    "short": int(a["short"]),
                    "outdoor": _r(a["out_sum"] / a["out_n"]) if a["out_n"] else None,
                    "indoor": _r(a["in_sum"] / a["in_n"], 2) if a.get("in_n") else None,
                    "cond_pct": _r(100 * a["cond_s"] / a["smp_s"]) if a["smp_s"] >= 300 else None,
                    "delta_t": _r(a["dt_sum"] / a["dt_n"]) if a["dt_n"] else None,
                    "samples": int(a["out_n"]),
                    # samples from hours in which the burner state was known
                    "samples_ok": int(a["ok_n"]),
                }
            )
        return out

    def _complete_days(self, days: int) -> list[dict[str, Any]]:
        today = dt_util.now().date().isoformat()
        # A day counts if it is in the past and has at least ~20h of samples,
        # not counting hours in which the burner entity was mostly unavailable.
        return [
            d
            for d in self.daily(days)
            if d["date"] != today and d["outdoor"] is not None and d["samples_ok"] >= 20 * 60 * 60 / SAMPLE_INTERVAL_SECONDS
        ]

    @property
    def daily_metric(self) -> str:
        """What a day's heating is measured in: kWh with modulation + power, else burn hours."""
        return "kwh" if self.has_power else "burn_h"

    def regression(self, days: int = 30) -> dict[str, float] | None:
        """Linear fit heat = a + b*outdoor over complete days (heat: kWh or burn hours)."""
        metric = self.daily_metric
        ds = self._complete_days(days)
        if metric != "burn_h":
            # days from before the energy source was configured have no kWh
            measured = [d for d in ds if self._measured(d, metric)]
            if len(measured) >= 3:
                ds = measured
            else:
                metric = "burn_h"
        pts = [(d["outdoor"], d[metric]) for d in ds]
        if len(pts) < 3:
            return None
        n = len(pts)
        mx = sum(p[0] for p in pts) / n
        my = sum(p[1] for p in pts) / n
        sxx = sum((p[0] - mx) ** 2 for p in pts)
        if sxx < 1:
            return None
        sxy = sum((p[0] - mx) * (p[1] - my) for p in pts)
        b = sxy / sxx
        a = my - b * mx
        syy = sum((p[1] - my) ** 2 for p in pts)
        r2 = (sxy * sxy) / (sxx * syy) if syy > 0 else 0.0
        res: dict[str, Any] = {"slope": round(b, 3), "intercept": round(a, 3), "r2": round(r2, 2), "n": n, "metric": metric}
        # A nearly flat or noisy line crosses zero anywhere (258 °C, -40 °C...):
        # only report a balance point the data can actually support.
        # a "day with burn": 15 min, or the energy of 15 min at ~10 kW
        min_day = BP_MIN_BURN_H if metric == "burn_h" else BP_MIN_BURN_H * 10
        burn_days = sum(1 for p in pts if p[1] >= min_day)
        if n < BP_MIN_DAYS or burn_days < BP_MIN_BURN_DAYS:
            res["balance_reason"] = "few_days"
        elif b >= 0 or r2 < BP_MIN_R2:
            res["balance_reason"] = "weak_fit"
        elif not BP_RANGE[0] <= -a / b <= BP_RANGE[1]:
            res["balance_reason"] = "out_of_range"
        else:
            res["balance_point"] = round(-a / b, 1)
        return res

    @staticmethod
    def _measured(day: dict[str, Any], field: str) -> bool:
        """A day counts for kWh/gas only if the source was recording it:
        a day with burning but zero energy/gas predates the source."""
        return day.get(field, 0) > 0 or day.get("burn_h", 0) < 0.05

    def burn_per_hdd(self, days: int = 7, field: str = "burn_h") -> float | None:
        """Heating (burn hours, kWh or gas) per heating degree-day, last full days."""
        ds = self._complete_days(days + 1)[-days:]
        if field != "burn_h":
            ds = [d for d in ds if self._measured(d, field)]
        hdd = sum(max(0.0, HDD_BASE - d["outdoor"]) for d in ds)
        used = sum(d[field] for d in ds)
        return round(used / hdd, 3) if hdd >= 1 else None

    def timeline(self, hours: int = 24) -> list[list[Any]]:
        now = dt_util.utcnow().timestamp()
        out = []
        for c in self.cycles:
            end = c.get("end")
            if (end or now) < now - hours * 3600:
                continue
            out.append(
                [
                    int(c["start"]),
                    int(end) if end else None,
                    1 if c.get("short") else 0,
                    1 if c.get("inferred") else 0,
                ]
            )
        return out

    def demand_timeline(self, hours: int = 24) -> list[list[Any]]:
        now = dt_util.utcnow().timestamp()
        return [
            [int(d["start"]), int(d["end"]) if d.get("end") else None]
            for d in self.demands
            if (d.get("end") or now) >= now - hours * 3600
        ]

    # ------------------------------------------------------------- outputs
    def _notify(self, kind: str, title: str, message: str) -> None:
        svc = str(self._opt(CONF_NOTIFY_SERVICE, DEFAULT_NOTIFY_SERVICE)).strip()
        if not svc:
            return
        now = dt_util.utcnow().timestamp()
        if now - self.last_alert.get(kind, 0) < ALERT_THROTTLE_S:
            return
        self.last_alert[kind] = now
        tag = f"{DOMAIN}_{slugify(self.name)}_{kind}"
        if svc.startswith("notify.") and self.hass.states.get(svc) is not None:
            domain, service = "notify", "send_message"
            data: dict[str, Any] = {"entity_id": svc, "title": title, "message": message}
        else:
            if "." not in svc:
                svc = f"notify.{svc}"
            domain, service = svc.split(".", 1)
            data = {"title": title, "message": message, "data": {"tag": tag}}

        async def _send() -> None:
            try:
                await self.hass.services.async_call(domain, service, data, blocking=True)
            except Exception as err:  # noqa: BLE001 - never break monitoring
                _LOGGER.warning("%s: notification via %s.%s failed: %s", self.name, domain, service, err)

        self.hass.async_create_task(_send())

    def _csv(self, now: float, event: str, **kw: Any) -> None:
        if not self._opt(CONF_CSV_LOG, DEFAULT_CSV_LOG):
            return
        ts = dt_util.as_local(dt_util.utc_from_timestamp(now)).strftime("%Y-%m-%d %H:%M:%S")
        vals = [
            ts,
            event,
            kw.get("burn_min", ""),
            kw.get("off_min", ""),
            _r(self.outdoor_temp()),
            _r(self.flow_temp()),
            _r(self.return_temp()),
            _r(self.indoor_avg(), 2),
            kw.get("extra", ""),
        ]
        self._csv_buf.append(";".join("" if v is None else str(v) for v in vals) + "\n")
        if not self._csv_flushing:
            self._csv_flushing = True
            self.hass.async_create_task(self._csv_flush())

    async def _csv_flush(self) -> None:
        """Write buffered lines in order (one writer at a time)."""
        path = self.csv_path

        def _write(lines: list[str]) -> None:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            new = not os.path.exists(path)
            with open(path, "a", encoding="utf-8") as fh:
                if new:
                    fh.write("time;event;burn_min;off_min;outdoor;flow;return;indoor_avg;extra\n")
                fh.writelines(lines)

        try:
            while self._csv_buf:
                lines, self._csv_buf = self._csv_buf, []
                try:
                    await self.hass.async_add_executor_job(_write, lines)
                except OSError as err:
                    _LOGGER.warning("%s: cannot write CSV %s: %s", self.name, path, err)
        finally:
            self._csv_flushing = False

    @callback
    def _notify_entities(self) -> None:
        self._stats_cache = None
        async_dispatcher_send(self.hass, SIGNAL_UPDATE.format(self.entry.entry_id))
