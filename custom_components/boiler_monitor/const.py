"""Constants for Boiler Monitor."""
from __future__ import annotations

DOMAIN = "boiler_monitor"
VERSION = "1.10.0"

# Config (entities) — set in config flow
CONF_NAME = "name"
CONF_BURNER = "burner_entity"
CONF_BURNER_ON_STATE = "burner_on_state"
CONF_FLOW_TEMP = "flow_temp_entity"
CONF_RETURN_TEMP = "return_temp_entity"
CONF_OUTDOOR_TEMP = "outdoor_temp_entity"
CONF_INDOOR_TEMPS = "indoor_temp_entities"
CONF_SEASON_ENTITY = "season_entity"
CONF_SEASON_STATE = "season_state"
CONF_FLOW_SETPOINT = "flow_setpoint_entity"
CONF_THERMOREG = "thermoregulation_entity"
CONF_PRESSURE = "pressure_entity"
CONF_THERMOSTAT = "thermostat_entity"
CONF_WEATHER = "weather_entity"
CONF_FLAME = "flame_entity"
CONF_DHW = "dhw_entity"  # on while the boiler makes domestic hot water
CONF_MODULATION = "modulation_entity"  # burner modulation, %
CONF_POWER_MAX = "max_power_kw"  # heat output at 100 % modulation, kW
CONF_POWER_MIN = "min_power_kw"  # heat output at the lowest modulation, kW
CONF_STARTS = "burner_starts_entity"  # the boiler's own ignition counter
CONF_OPERATING_HOURS = "burner_operating_hours_entity"
CONF_GAS = "gas_entity"  # gas meter (total increasing), m³ or kWh
CONF_THERMOREG_STATE = "thermoregulation_on_state"
# pseudo-key: an outdoor sensor OR a weather entity
HAS_OUTDOOR = "_outdoor"
HAS_ENERGY = "_energy"  # heat in kWh known: modulation + power, or a gas meter

# Options (tuning) — editable later
CONF_SHORT_CYCLE_MIN = "short_cycle_minutes"
CONF_RETURN_THRESHOLD = "return_threshold"
CONF_RETURN_HOT_MINUTES = "return_hot_minutes"
CONF_EFFECT_DELAY_MIN = "effect_check_minutes"
CONF_MIN_RISE = "min_temp_rise"
CONF_NOTIFY_SERVICE = "notify_service"
CONF_CSV_LOG = "csv_log"
CONF_MIN_BURN_SECONDS = "min_burn_seconds"
CONF_PRESSURE_MIN = "pressure_min"
CONF_PRESSURE_MAX = "pressure_max"
CONF_TARGET_ONLY_BURNING = "target_only_burning"

DEFAULT_BURNER_ON_STATE = "on"
DEFAULT_SEASON_STATE = "on"
DEFAULT_SHORT_CYCLE_MIN = 10
DEFAULT_RETURN_THRESHOLD = 53.0
DEFAULT_RETURN_HOT_MINUTES = 15
DEFAULT_EFFECT_DELAY_MIN = 45
DEFAULT_MIN_RISE = 0.2
DEFAULT_NOTIFY_SERVICE = ""
DEFAULT_CSV_LOG = True
DEFAULT_MIN_BURN_SECONDS = 20
DEFAULT_PRESSURE_MIN = 1.0
DEFAULT_PRESSURE_MAX = 2.5
DEFAULT_TARGET_ONLY_BURNING = True

# Hours with the burner entity unavailable for longer than this are left out
# of the comfort points, the heating curve and the "complete day" check.
MAX_NA_S_PER_HOUR = 600
# Flow targets below this are a sensor reporting 0 / garbage, never a setpoint.
MIN_VALID_FLOW_TARGET = 10.0

# Flame entity: a burn the cloud flame sensor missed shows up as a jump in
# the flow temperature while there is heat demand and no flame is reported.
FLAME_INFER_RISE = 4.0  # °C between two flow readings
FLAME_INFER_S = 60  # burn time credited to such an ignition
FLAME_INFER_GUARD_S = 120  # ignore jumps this soon after a reported flame
# Flame entity unavailable (cloud integration still loading, outage): count no
# burn at first, fall back to the demand only after this long.
FLAME_NA_FALLBACK_S = 600

# Modulation at or below this is "running at minimum"
MOD_LOW_PCT = 10.0

# Retention
CYCLE_RETENTION_HOURS = 7 * 24
DAILY_RETENTION_DAYS = 60
SAMPLE_INTERVAL_SECONDS = 60
COMFORT_DAYS = 14

STORAGE_VERSION = 1

EVENT_SHORT_CYCLE = f"{DOMAIN}_short_cycle"
EVENT_CONDENSATION_LOST = f"{DOMAIN}_condensation_lost"
EVENT_INEFFECTIVE = f"{DOMAIN}_heating_ineffective"
EVENT_CYCLE_END = f"{DOMAIN}_cycle_end"
EVENT_PRESSURE = f"{DOMAIN}_pressure_problem"
EVENT_REGULATION = f"{DOMAIN}_regulation_changed"

MODE_CURVE = "weather_compensation"
MODE_FIXED = "fixed"

SIGNAL_UPDATE = f"{DOMAIN}_update_{{}}"

STATUS_HEATING = "heating"
STATUS_IDLE = "idle"
STATUS_DEMAND = "demand"  # heat demand, flame off (flame entity configured)
STATUS_DHW = "hot_water"  # the boiler is making domestic hot water (DHW entity configured)
STATUS_OFF_SEASON = "off_season"
STATUS_UNAVAILABLE = "unavailable"

CARD_URL = f"/{DOMAIN}/boiler-monitor-card.js"
