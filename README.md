<img src="docs/images/icon.png" alt="Boiler Monitor icon" width="96" align="right">

# Boiler Monitoring for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/sandreialexandru/Boiler-Monitoring-for-Home-Assistant/actions/workflows/validate.yml/badge.svg)](https://github.com/sandreialexandru/Boiler-Monitoring-for-Home-Assistant/actions/workflows/validate.yml)
![License](https://img.shields.io/github/license/sandreialexandru/Boiler-Monitoring-for-Home-Assistant)

A Home Assistant integration that monitors your gas boiler in depth: burner cycles, short-cycling, condensing efficiency (return temperature), flow/return ΔT, the actual effect on room temperature, and how burn time correlates with outdoor temperature. Use it to tune your weather-compensation curve. It ships with its own Lovelace card in **full** and **compact** modes, which loads automatically.

It works with any boiler. It needs three things: an entity that tells it when the burner is firing (or when there is heat demand) — a relay, a flame sensor, a `climate` entity or a text sensor —, one or more indoor temperature sensors, and an outdoor temperature (a sensor or a weather entity). Every other sensor is optional and switches on the reports that need it.

<p align="center">
  <img src="docs/images/card-full-light.png" width="420" alt="Full card, light theme">
  &nbsp;
  <img src="docs/images/card-full-dark.png" width="420" alt="Full card, dark theme">
</p>

<p align="center">
  <img src="docs/images/card-fixed-flow.png" width="420" alt="Fixed flow temperature chart">
  &nbsp;
  <img src="docs/images/card-fixed-flow-dark.png" width="420" alt="Fixed flow temperature chart, dark theme">
</p>

<p align="center">
  <img src="docs/images/card-compact-light.png" width="420" alt="Compact card, light theme">
  &nbsp;
  <img src="docs/images/card-compact-dark.png" width="420" alt="Compact card, dark theme">
</p>

---

## Contents

- [Features](#features)
- [Installation](#installation)
- [Configuration](#configuration)
- [Entities](#entities)
- [The card](#the-card)
- [Reading the card: a plain-language guide](#reading-the-card-a-plain-language-guide)
- [Events, services and CSV log](#events-services-and-csv-log)
- [How the numbers are calculated](#how-the-numbers-are-calculated)
- [Using it to tune your heating curve](#using-it-to-tune-your-heating-curve)
- [Example: ESPHome relay + DS18B20](#example-esphome-relay--ds18b20)
- [FAQ / troubleshooting](#faq--troubleshooting)
- [Development](#development)

## Features

| | |
|---|---|
| 🔥 **Cycle statistics** | cycles today, cycles per hour, average burn and off times, duty cycle, burn time today, last burn |
| 🔁 **Short-cycling detection** | flags any restart sooner than *N* minutes after the previous stop. The off-time is measured from the stored stop time, so a Home Assistant restart never produces a false alarm |
| 💧 **Condensing efficiency** | % of burn time with the return below the condensing threshold, plus an alert when the return stays too hot |
| 🌡️ **Flow/return ΔT** | live, and as a daily average |
| 🎯 **Flow target vs actual** | compares the real flow temperature with the boiler's setpoint and knows whether the boiler runs on **weather compensation** (automatic thermoregulation) or a **fixed flow temperature**. The card draws the real heating curve, or the fixed flow line |
| 🧯 **Pressure** | heating-circuit pressure with low/high alert (all year) and a 7-day trend to spot slow leaks |
| 🛋️ **Comfort vs outdoor** | compares the rooms with the thermostat setting, hour by hour, and gives a plain verdict: *slope too low / too high*, *offset too low / too high*, or *curve OK*, with a confidence level |
| ⏱️ **Warm-up time & pre-heat** | learns how many minutes the house needs per °C at each outdoor temperature, and when heating must start to reach a temperature at a given time (with the weather forecast) |
| 🏠 **Heating effect** | measures how much the rooms actually warmed after the burner started (°C/h) and alerts when the boiler burns without effect |
| 📈 **Outdoor correlation** | daily burn hours vs outdoor temperature, linear regression, **balance point**, **burn hours per degree-day** |
| 🏠 **Heat loss** | how many watts the home loses per °C of indoor–outdoor difference, plus an estimate of the free heat (people, appliances, sun). Independent of the weather, so it shows the effect of balancing, insulation or the neighbours heating |
| 📐 **Recommended curve** | the flow temperatures that would keep the rooms exactly at the thermostat setting with the burner running most of the time: flow at 0 °C and −10 °C, and the slope factor to set on the boiler |
| ❄️ **Season gating** | optionally pauses all monitoring outside the heating season, so domestic-hot-water starts in summer don't count |
| 🔔 **Alerts** | problem binary sensors, HA events, optional push notifications (tagged, max 1/hour per type) |
| 🗒️ **CSV log** | every START / STOP / SHORT_CYCLE / RETURN_HOT / INEFFECTIVE event, ready for Excel |
| 🧩 **UI-only setup** | config flow, options flow, reconfigure. No YAML, no helpers, no File integration |
| 🌍 **Translations** | English, Romanian |

## Installation

### HACS (recommended)

1. HACS → **Integrations** → ⋮ → **Custom repositories**
2. Add `https://github.com/sandreialexandru/Boiler-Monitoring-for-Home-Assistant`, category **Integration**
3. Install **Boiler Monitor** and restart Home Assistant

### Manual

Copy `custom_components/boiler_monitor` into `/config/custom_components/` and restart Home Assistant.

### Add the integration

**Settings → Devices & services → Add integration → Boiler Monitor**

The card is registered automatically, so you don't need to add a dashboard resource. If it doesn't show up in the card picker right away, hard-refresh the browser (Ctrl+F5).

## Configuration

### Step 1: entities (set at creation, change later via ⋮ → **Reconfigure**)

| Field | Required | Description |
|---|---|---|
| Name | ✅ | Used for entity IDs (`sensor.<name>_status`…) |
| Burner / heat-demand entity | ✅ | `switch`, `binary_sensor`, `input_boolean`, `climate` or `sensor` |
| State meaning "burner on" | ✅ | `on` for switches and binary sensors. For a **climate** entity, the `hvac_action` value (`heating`). For a text sensor, the exact state string. For a **numeric** sensor, a threshold: `>60` = on above 60 (e.g. a smart plug's power in W), `<5` = on below 5 |
| Indoor temperature sensors | ✅ | One or more; their average is the room temperature |
| Outdoor temperature sensor | ✅ *or weather* | Outside air temperature. If both this and a weather entity are set, this sensor wins |
| Weather entity | ✅ *or outdoor sensor* | Without an outdoor sensor, its current temperature is the outdoor temperature. With an hourly forecast (e.g. Tomorrow.io), `estimate_preheat` also uses the forecast |
| Flame sensor | – | A `binary_sensor` that is on while the flame burns (e.g. Ariston *is flame on*). With it, the burner entity above becomes **heat demand** and only demand **and** flame counts as a burn. See [Relay + flame sensor](#relay--flame-sensor) |
| Flow temperature sensor | – | Enables ΔT |
| Return temperature sensor | – | Enables condensing ratio and the condensation-lost alert |
| Flow target / setpoint sensor | – | The flow temperature the boiler aims for (e.g. Ariston *CH flow setpoint temp*). Enables flow-vs-target and the heating-curve chart |
| Automatic thermoregulation entity | – | Switch that turns weather compensation on/off (e.g. Ariston *automatic thermoregulation*). ON = curve, OFF = fixed flow. The card adapts to it. A `select` or text sensor works too |
| State meaning "thermoregulation on" | – | Only for a `select` / sensor: the option that means weather compensation, e.g. `auto` or `weather`. Empty = `on` |
| Room thermostat (climate) | – | The climate entity that decides when to heat (e.g. a Generic Thermostat). Its target temperature is the comfort reference. Enables the comfort verdict and the pre-heat time |
| Heating circuit pressure sensor | – | In bar (e.g. Ariston *heating circuit pressure*). Enables the pressure alert and the 7-day trend |
| Domestic hot water active | – | On while the boiler heats hot water (e.g. OpenTherm *DHW active*, ems-esp, ebusd). That burner time is not counted as heating and the status shows `hot_water` |
| Modulation sensor | – | Burner modulation in % (e.g. OpenTherm *relative modulation level*) |
| Maximum / minimum heating power | – | kW from the data plate (e.g. 24 / 3.5). With modulation: heat power and energy in kWh |
| Burner-starts counter | – | The boiler's own count of burner starts. More accurate than counting the relay |
| Gas meter | – | A total-increasing meter in m³ or kWh. A reset of the meter is ignored. Ariston NET users can pick *central heating total energy consumption* (kWh, heating only) |
| Heating-season entity / state | – | e.g. `input_boolean.heating_season` = `on`, `climate.x` = `heat`, or an `input_select` option. Leave it empty to monitor all year |

The form refuses to save without the required fields. Entries created with an older version keep working; ⋮ → **Reconfigure** asks for the missing ones the next time you open it.

#### What each optional sensor enables

Leave a sensor empty and the reports that depend on it are not created at all — no empty entities, no blank card sections.

| Optional sensor | Entities | On the card |
|---|---|---|
| Flame sensor | heat demand time today, flame share of demand, ignitions per demand hour, status `demand` | demand band on the timeline, three tiles |
| Flow temperature | ΔT *(with return)*, flow vs target *(with setpoint)* | Flow, ΔT; missed-ignition detection *(with flame)* |
| Return temperature | condensing ratio, ΔT *(with flow)*, *Condensation lost* | Return, Condensing tile |
| Flow target / setpoint | flow vs target *(with flow)*, heating curve slope | Target, heating curve / fixed flow chart |
| Automatic thermoregulation | regulation mode | curve vs fixed mode on the chart |
| Room thermostat | comfort verdict, comfort gap, pre-heat time | Comfort vs outdoor |
| Pressure | pressure change 7 d, *Pressure problem* | Pressure |
| Hot water active | status `hot_water`; hot-water burns are not heating cycles | blue *Hot water* status |
| Modulation | modulation, average modulation 24 h, time at minimum 24 h | *Energy* group |
| Modulation + max power | heat power, heat energy today, energy per degree-day; the balance point is fitted on **kWh** instead of burn hours | *Energy* group, *Energy vs outdoor* chart, kWh in the day tooltips |
| Burner-starts counter | boiler starts today, boiler starts per demand hour | *Ignitions* pill uses the boiler's own count |
| Gas meter | gas today, gas per degree-day (unit follows the meter) | *Gas* group, gas in the day tooltips |

| Flow + thermostat (+ outdoor) | recommended flow at 0 °C, recommended curve slope | *Recommended curve* on the Curve tab (or on Comfort without a setpoint sensor) |
| Indoor + outdoor + energy (modulation + max power, or gas meter) | heat loss (W/°C) | *Heat loss* on the History tab |

Days recorded before an energy or gas source was added are left out of the kWh/gas averages, so adding one later does not skew them.


> **Which burner entity should I pick?**
> If the boiler is switched by a relay from a thermostat (e.g. Generic Thermostat + ESPHome relay), the relay shows *heat demand*, not the flame. On its own it cannot see the boiler stopping the flame while the relay still asks for heat. If your boiler integration exposes the flame state, set it as the **Flame sensor** as well (next section).

### Relay + flame sensor

A modulating boiler does not burn all the time the relay is closed. When the house needs less heat than the boiler's minimum power, it fires for a minute or two, overshoots the flow target, stops, waits, and fires again, while the relay stays on the whole time. Seen through the relay alone, that is one long, healthy burn. It is really an internal short cycle.

With both entities set:

| | Relay (demand) | Flame | Counted as |
|---|---|---|---|
| Heating | on | on | **burn** |
| Boiler pausing on its own | on | off | **demand, flame off**: not burn time, the next ignition is a new cycle |
| Domestic hot water | off | on | ignored |
| Idle | off | off | idle |

- **Burn time, cycles, short cycles, average burn/off, condensing %, ΔT and flow-vs-target** use the flame.
- **Warm-up time** and the **heating-effect check** use the demand: they are about the house, not about how the boiler spreads the heat.
- **Missed ignitions.** Cloud flame sensors (Ariston, …) are polled about once a minute and miss burns of a minute or less. If a flow sensor is set, a jump of ≥ 4 °C in the flow temperature during demand, with no flame reported in the last 2 minutes, is counted as a 1-minute burn. These show lighter on the timeline and are counted in `inferred_starts_24h`.
- If the flame sensor is unavailable (e.g. the cloud integration still loading after a restart), nothing is counted as burn for the first 10 minutes; after that the relay is used alone until the flame sensor comes back.
- Hot water drawn while the relay is on cannot be told apart from heating and is counted as burn, unless a **hot-water entity** is set.
- Statistics recorded before the flame sensor was added stay as they were (relay time). Use the `reset_statistics` action for a clean start.

### Step 2: tuning (⋮ → **Configure**)

| Option | Default | Meaning |
|---|---|---|
| Short-cycle threshold | 10 min | A restart sooner than this after a stop counts as a short cycle |
| Return temperature threshold | 53 °C | Above this, a condensing boiler stops condensing (≈ 55 °C dew point for natural gas; 53 °C leaves a margin) |
| Minutes above threshold before alert | 15 min | How long the return must stay hot (while burning) before *Condensation lost* triggers |
| Heating-effect check delay | 45 min | How long after a start to measure the room temperature rise |
| Minimum expected room rise | 0.2 °C | Below this, *Heating ineffective* triggers |
| Ignore burns shorter than | 20 s | Relay chatter / ignition glitches are discarded entirely |
| Notification service | – | `notify.mobile_app_your_phone` **or** a notify entity. Leave empty for no push |
| Write CSV log | on | `/config/boiler_monitor/<name>.csv` |
| Sample flow target only while burning | on | The flow target for the heating curve is read only while the burner fires. Turn it off if your boiler reports the real target when idle too |
| Minimum / maximum pressure | 1.0 / 2.5 bar | Outside this range *Pressure problem* triggers (clears with 0.05 bar hysteresis) |

## Entities

All entities belong to one device named after your integration. The examples use the name **Centrala**.

### Sensors

| Entity | Unit | Description |
|---|---|---|
| `sensor.centrala_status` | – | `heating` / `demand` (flame sensor set: heat demand, flame off) / `hot_water` (hot-water entity set) / `idle` / `off_season` / `unavailable`. Its attributes carry everything the card needs |
| `sensor.centrala_cycles_today` | cycles | Burner starts since local midnight |
| `sensor.centrala_short_cycles_today` | cycles | Of which short cycles |
| `sensor.centrala_cycles_per_hour_24h` | cycles/h | Rolling 24 h |
| `sensor.centrala_average_burn_time_24h` | min | Typical burn duration (median), rolling 24 h |
| `sensor.centrala_average_off_time_24h` | min | Typical pause before each start (median), rolling 24 h. With a flame sensor only pauses inside a heat demand count, not the night without demand |
| `sensor.centrala_last_burn_duration` | min | |
| `sensor.centrala_duty_cycle_24h` | % | Share of the last 24 h with the burner on |
| `sensor.centrala_burn_time_today` | h | `total_increasing`, so it works with long-term statistics and the statistics-graph card |
| `sensor.centrala_heat_demand_time_today` | h | Time with the relay on since midnight *(needs flame sensor)* |
| `sensor.centrala_flame_share_of_demand_24_h` | % | Flame time ÷ demand time, last 24 h. Low = the boiler fires only briefly while the relay asks for heat *(needs flame sensor)* |
| `sensor.centrala_ignitions_per_demand_hour_24_h` | starts/h | Ignitions per hour of demand, last 24 h. Above ~4 the boiler is cycling on its own *(needs flame sensor)* |
| `sensor.centrala_condensing_ratio_24h` | % | Share of burn time with return < threshold *(needs return)* |
| `sensor.centrala_flow_return_dt` | °C | Live flow − return *(needs flow + return)* |
| `sensor.centrala_heating_rate` | °C/h | Room warming rate from the last effect check *(needs indoor)* |
| `sensor.centrala_balance_point` | °C | Outdoor temperature at which the house needs no heating *(needs outdoor, ≥ 3 full days)* |
| `sensor.centrala_burn_hours_per_degree_day_7d` | h/°C·day | Burn hours ÷ heating degree-days over the last 7 full days *(needs outdoor)* |
| `sensor.centrala_regulation_mode` | – | `weather_compensation` / `fixed` *(needs thermoregulation entity)* |
| `sensor.centrala_flow_vs_target_24h` | °C | Average of actual flow − target while burning, last 24 h. The first 5 minutes of each burn (warm-up) are ignored *(needs flow + setpoint)* |
| `sensor.centrala_heating_curve_slope` | °C/°C | How many °C the flow target rises for each °C colder outside, fitted from the last 7 days in weather-compensation mode *(needs setpoint + outdoor)* |
| `sensor.centrala_pressure_change_7d` | bar | Pressure now vs the oldest day of the last week. A steady negative value means a slow leak *(needs pressure)* |
| `sensor.centrala_comfort_verdict` | – | `ok`, `slope_low`, `slope_high`, `offset_low`, `offset_high` or `insufficient_data`. Attributes hold the numbers behind it *(needs thermostat + outdoor)* |
| `sensor.centrala_comfort_gap_24h` | °C | Average of rooms − thermostat target over the last 24 steady hours *(needs thermostat)* |
| `sensor.centrala_heat_up_time_per_degc` | min/°C | How long the house needs to warm up by 1 °C at the current outdoor temperature *(needs indoor sensors or thermostat)* |
| `sensor.centrala_pre_heat_time` | min | How long it would take, from now, to reach the thermostat target *(needs thermostat)* |
| `sensor.centrala_modulation` · `_average_modulation_24h` · `_time_at_minimum_modulation_24h` | % | Live modulation, its average while burning, and the share of burn time at ≤ 10 % *(needs modulation)* |
| `sensor.centrala_heat_power` | kW | max power × modulation, never below the minimum power; 0 when not burning *(needs modulation + max power)* |
| `sensor.centrala_heat_energy_today` | kWh | Heat produced since midnight, `total_increasing` *(needs modulation + max power)* |
| `sensor.centrala_heat_energy_per_degree_day_7d` | kWh/°C·day | *(needs modulation + max power + outdoor)* |
| `sensor.centrala_boiler_starts_today` · `_boiler_starts_per_demand_hour` | starts | From the boiler's counter *(needs starts counter)* |
| `sensor.centrala_gas_today` · `_gas_per_degree_day_7d` | m³ (meter unit) | *(needs gas meter; per degree-day also outdoor)* |
| `sensor.centrala_heat_loss` | W/°C | Heat delivered ÷ (24 h × indoor−outdoor) over the last 7 full days. It includes the free heat, so the attributes on the status sensor also give a fitted value over 30 days and the free heat in W. Gas in m³ is counted at 10.55 kWh/m³ *(needs indoor, outdoor and modulation + max power or a gas meter)* |
| `sensor.centrala_recommended_flow_at_0_degc` · `_recommended_curve_slope` | °C · °C/°C | The flow at 0 °C outside, and the slope, that would hold the thermostat setting with the burner on ~90 % of the time. Compare with *Heating curve slope* and the boiler's flow target. The slope is given only once the outdoor range is wide enough (≥ 4 °C) *(needs flow, thermostat, outdoor)* |


### Binary sensors

| Entity | Device class | On when |
|---|---|---|
| `binary_sensor.centrala_burner` | heat | Burner on (and in season) |
| `binary_sensor.centrala_short_cycling` | problem | A short cycle happened in the last 60 minutes |
| `binary_sensor.centrala_condensation_lost` | problem | Return above threshold for *N* minutes while burning. Clears when the return drops 1 °C below the threshold or the burner stops |
| `binary_sensor.centrala_heating_ineffective` | problem | The last effect check measured less than the minimum rise |
| `binary_sensor.centrala_pressure_problem` | problem | Pressure below the minimum or above the maximum |

## The card

### Full card: all options

```yaml
type: custom:boiler-monitor-card
entity: sensor.centrala_status   # the Status sensor of the integration (required)
title: Centrala                  # optional, defaults to the device name
mode: full                       # full | compact
tabs: true                       # Now / History / Curve / Comfort tabs (false = everything stacked)
show_timeline: true              # 24 h chart: flow, return, target, flames and demand (zoomable)
show_daily: true                 # last 14 days: burn hours per day + outdoor avg
show_correlation: true           # burn vs outdoor scatter + regression + balance point
show_curve: true                 # heating curve (weather compensation) or fixed-flow chart
show_comfort: true               # comfort vs outdoor + tuning verdict (needs a thermostat)
show_heatup: true                # how fast the house warms up + pre-heat time
```

### Compact card

```yaml
type: custom:boiler-monitor-card
entity: sensor.centrala_status
mode: compact
```

The compact card shows the status, active alerts as icons, four key numbers and a slim 24 h timeline. It fits a wall tablet or a sidebar.

### What's on the full card

The full card is split into **tabs**, so a phone shows one screen at a time. The tab you pick is remembered on that device. With `tabs: false` all sections are stacked in the same order.

| Tab | What it shows |
|---|---|
| **Now** | header and alerts; **health summary** (condensing, ignitions per hour, pressure, comfort verdict, coloured green / amber / red); live values (flow, target with *curve* / *fixed*, return, ΔT, outdoor, indoor); the **24 h chart**; tiles grouped as *Burns · 24 h* and *Today* |
| **History** | last 14 days (burn time per day) and burn vs outdoor (balance point) |
| **Curve** | heating curve or fixed flow chart, if a setpoint sensor is set |
| **Comfort** | comfort vs outdoor verdict and the warm-up model, if a thermostat is set |

A tab without data (e.g. *Curve* without a setpoint sensor) is not shown.

**The 24 h chart** draws, from the Home Assistant recorder, the **flow** (orange) and **return** (blue) temperatures, the **flow target** (dashed, only while heating, because many boilers report a meaningless value while idle), the **flames** as a lane at the bottom (red = short cycle, lighter = ignition seen from a flow jump) and, with a flame sensor, the **heat demand** as a pale band. Hover or tap anywhere to read the values at that minute. It can be zoomed down to 15 minutes (see *Zooming the charts*). The temperatures are read again every 5 minutes.

Durations are always in hours and minutes (`2 h 14 min`, `45 min`), never decimal hours. Tapping a value opens the more-info dialog of the underlying entity. The card follows your theme (light/dark), works in masonry and sections views, and has a visual editor.

### Tooltips

Hover any bar, dot or timeline segment with the mouse, or **tap** it on a phone or tablet, to see its details. Tap again, or tap anywhere else on the card, to close it.

| Where | What the tooltip shows |
|---|---|
| Last 24 hours (anywhere on the chart) | the time, flow, return and target at that minute, whether it was burning, in demand or off, and the duration of that burn |
| Last 14 days (a bar) / Burn vs outdoor (a dot) | the day, burn time, cycles (and how many were short), average outdoor temperature, condensing %, average ΔT |
| Heating curve (a dot) | the day and hour, outdoor temperature, target flow, actual flow, actual − target, regulation mode |
| Comfort vs outdoor (a dot) | the day and hour, outdoor, indoor, thermostat target, indoor − target, burner on %, short cycles |
| Warming up the house (a dot) | when it started, outdoor, from → to °C, how long it took, minutes per °C |

<p align="center">
  <img src="docs/images/tooltip-day.png" width="300" alt="Day tooltip">
  &nbsp;
  <img src="docs/images/tooltip-curve.png" width="300" alt="Heating-curve tooltip">
</p>

### Zooming the charts

The **Last 24 hours**, **Heating curve / Fixed flow**, **Comfort vs outdoor**, **Warming up** and **Burn vs outdoor** charts can be zoomed, so points that sit on top of each other can be told apart. The 24 h chart zooms on time only (down to 15 minutes), so a drag selects a time range and the temperature axis stays the same.

| | Mouse | Touch (phone, wall tablet) |
|---|---|---|
| Zoom into an area | drag a box over it | pinch with two fingers |
| Zoom in on a spot | double-click | double-tap |
| Move around when zoomed | – (use the box or the buttons) | drag with one finger |
| Zoom with the wheel | **Ctrl/⌘ + wheel** (the plain wheel keeps scrolling the dashboard) | – |
| Buttons (top-right of the chart) | **+** zoom in, **−** zoom out, **⟲** reset | same |

**Overlapping points.** Hovering or tapping lists **every point under your finger**, not just the top one: up to three are shown in full, with "+N more" for the rest. A ring marks the closest point. Zoom in to separate them.

The zoom stays as you left it while the card refreshes with new data. It resets when the page is reloaded.

<p align="center">
  <img src="docs/images/card-24h-zoom.png" width="420" alt="24 h chart zoomed to a few hours, with the values at one minute">
  &nbsp;
  <img src="docs/images/zoom-curve.png" width="420" alt="Zoomed heating curve">
</p>

A complete example dashboard view is in [`examples/dashboard.yaml`](examples/dashboard.yaml).

## Reading the card: a plain-language guide

The ranges below are rules of thumb for a gas condensing boiler with radiators. Every house is different. What matters most is how **your own** numbers change over time.

### Live values

| Value | What it is | Good | Watch out |
|---|---|---|---|
| **Flow** | water leaving the boiler towards the radiators | 35–55 °C, lower when it's milder outside | above 65 °C when it's only a few degrees below zero |
| **Target** | the flow temperature the boiler is aiming for. *curve* = it follows the outdoor temperature, *fixed* = a constant value you set | – | – |
| **Return** | water coming back from the radiators | **below the threshold** (green) | **red**: the boiler has stopped condensing |
| **ΔT** | flow − return: how much heat the radiators gave off | 10–20 °C | below 8 °C: pump too fast or water bypassing the radiators |
| **Pressure** | water pressure in the heating circuit. The arrow (↓0.2) appears when it moved ≥ 0.1 bar in a week | 1.0–2.0 bar | red: outside the min/max you set. A steady ↓ week after week means a slow leak |

### Statistics tiles

| Tile | Meaning | Good | Problem |
|---|---|---|---|
| **Cycles today** | burner starts since midnight, with the short ones | few starts, 0 short | many short cycles |
| **Cycles / h** | starts per hour, averaged over 24 h | ≤ 2–3 | > 4 (turns amber) |
| **Typical burn** | how long the burner runs each time (median) | ≥ 10–15 min | < 5–7 min |
| **Typical pause** | pause between burns (median; with a flame sensor only while there is heat demand) | ≥ 10 min | a few minutes |
| **Duty 24h** | share of the last 24 h with the burner on | depends on the weather: 20–40 % in mild weather, 60–90 % in frost | 100 % for days in a row in frost: the boiler barely keeps up |
| **Burn today** | total burn time since midnight | – | compare with days of similar weather |
| **Condensing** | share of burn time with the return at or below the threshold | **≥ 80 %** (green) | < 50 % (red): efficiency lost |
| **Heating rate** | how fast the rooms warmed after the burner started | 0.3–1 °C/h | ≤ 0: burning without effect |
| **Demand today** *(flame sensor)* | how long the relay asked for heat since midnight | – | much longer than *Burn today* is normal in mild weather |
| **Flame / demand** *(flame sensor)* | share of the demand time with the flame on | 50–100 % | below ~30 % with many ignitions: the boiler's minimum power is too high for the load |
| **Ignitions / demand h** *(flame sensor)* | starts per hour while the relay is on | ≤ 2–3 | > 4 (amber): the boiler cycles on its own. Raise the anti-cycling delay in the boiler menu, open all radiator valves, or raise the curve a little |

### Last 24 hours

The lines show what the water did: **orange = flow**, **blue = return**, **dashed = the target** the boiler aimed for. In the lane at the bottom, every orange segment is one burn. Its width is how long it lasted, and the gap before it is the pause.
- **Flow rising quickly above the target, then falling** with each burn: the boiler fires at minimum power and stops on overshoot. Many such teeth per hour = cycling.
- **Flow steady close to the target** for a long time: the boiler modulates, which is what you want.
- **Return close to flow** (lines almost touching): little heat given off, the pump is fast or the house needs little heat. A wide gap = the radiators give off a lot.
- **Long, well-spaced segments** are what you want.
- **Many thin segments packed together** mean the boiler is switching on and off all the time.
- **Red** = short cycle (it restarted too soon after the previous stop). Note **when** they happen: often in the morning after a night set-back, or at midday when the sun comes out.
- The segment that **pulses** is the burn happening right now.
- With a **flame sensor**, a pale band behind the segments shows the heat demand (relay on). Thin flames spread along a long band mean the boiler keeps stopping and restarting while the thermostat asks for heat. Lighter segments are ignitions seen only from the flow jump.

### Last 14 days

One bar per day. Above the bar is the total burn time. Below it are **the day of the month** and **the average outdoor temperature** that day. The last bar is today, so it is still growing.
- Bars should be **taller on colder days**.
- A tall bar on a mild day is suspicious: a window left open, a curve set too high, guests…
- A **red cap** on top means there were short cycles that day.

### Heating curve (weather compensation)

When automatic thermoregulation is **on**, the boiler looks at the outdoor temperature and decides how hot the water should be. The colder it is, the hotter the water. That rule is the **heating curve**.

- **Orange dots**: one per hour = the target the boiler chose at that outdoor temperature.
- **Hollow blue circles**: the real flow during the same hour while burning (the first 5 minutes of each burn, while the water heats up, are left out).
- **Dashed line**: the straight line that fits the orange dots best.
- **Slope**: how many °C the target rises for each °C colder outside.
- **At 0 °C / at −10 °C**: the target read off the line.

**How the slope is calculated.** Every hour gives one point: (average outdoor temperature, average target). Over a few days you get dozens of points at different outdoor temperatures. The integration lays a straight ruler through them so that it passes as close as possible to all of them (a *least-squares* fit), and the slope is how steep that ruler is. Example, slope = 1.4:

| Outdoor | Target |
|---|---|
| 10 °C | 41 °C |
| 0 °C | 55 °C |
| −10 °C | 69 °C |

From 0 °C to −10 °C is 10 degrees colder, so the target rises by 10 × 1.4 = 14 °C. The slope needs at least **6 hours spanning ≥ 3 °C** of outdoor temperature. If all the points sit at the same outdoor temperature, the ruler could point anywhere.

> The slope here is in °C of flow per °C outdoor. The number you set in the boiler's menu is on the manufacturer's own scale and **will usually not be the same number**. What matters is how our slope moves when you change the setting.
>
> The boiler computes its curve from **its own** outdoor value. If you want this chart to match the boiler exactly, use the boiler's outdoor sensor (e.g. Ariston *Outside temp*) as the integration's outdoor sensor, or check that both read the same.

**Reading it:**

| You see | It means |
|---|---|
| Orange dots sit neatly on the line | the boiler follows its curve. Normal |
| Blue circles **on or slightly below** the orange dots | the boiler reaches its target. Ideal |
| Blue **well below** orange (5 °C or more), all the time | it can't reach the target: power limited, pump too fast, or it stops before getting there |
| Blue **above** orange, plus many short cycles | even at minimum power the boiler gives more heat than needed: it overshoots, stops, restarts |
| Orange dots scattered, not on a line | the target also changed for other reasons (settings changed, mode switched), or the outdoor sensor isn't the one the boiler uses |

*Actual vs target (24h)* under the chart is the average gap between blue and orange. Between −3 and +1 °C is good.

### Fixed flow temperature

When thermoregulation is **off**, the boiler always aims for the same flow temperature.

- **Dashed line**: the fixed flow temperature you set.
- **Hollow blue circles**: the real flow while burning, at different outdoor temperatures.

The blue circles should stay close to the line. The chart also makes one thing visible: with a fixed flow, **the water is just as hot at +10 °C outside as at −10 °C**. In mild weather that is far more than the house needs, which leads to short cycles and less condensing. If you see many circles on the warm side of the chart **and** short cycling, switching thermoregulation on is likely to help.

Every change of mode is written to the CSV log (`MODE`), and so is every change of the fixed temperature (`SETPOINT`), so you can tell what changed and when.

### Comfort vs outdoor

A well-tuned heating curve keeps the house at the thermostat setting **in any weather**. This chart checks exactly that.

- **Each dot is one hour**: outdoor temperature (horizontal) and *rooms − thermostat target* (vertical). 0 means the house was exactly at the setting.
- **Green band** = comfort zone (±0.5 °C). **Blue** dots = colder than set, **orange** = warmer than set.
- **Dashed line**: the trend. Flat = the same comfort whatever the weather.
- Hours in which you changed the thermostat setting, and the hour right after raising it (the house warming up after a night set-back), are **left out**, because there the house is *supposed* to be below the setting.

**The verdict** combines the rooms with what the burner was doing. With an on/off thermostat in front of the boiler, a curve set too **high** never shows up as a warm house (the thermostat switches it off), so it is read from short cycles and overshoot instead. A curve set too **low** shows up as a house that can't reach the setting in cold weather while the burner runs almost non-stop.

| Verdict | What it saw | What to do (weather compensation) | What to do (fixed flow) |
|---|---|---|---|
| ✅ **Curve looks right** | at the setting in cold and mild weather | nothing | nothing |
| ⬆️ **Slope too low** | below the setting when it's cold, burner on ≥ 80 % of the time; fine when mild | slope +0.1 … +0.2 | raise the fixed flow temperature, or switch thermoregulation on |
| ⬇️ **Slope too high** | above the setting when it's cold | slope −0.1 … −0.2 | lower the fixed flow temperature |
| ⬆️ **Offset too low** | below the setting in all weather | offset +1 … +2 °C | raise the fixed flow temperature |
| ⬇️ **Offset too high** | short cycles or overshoot in mild weather | offset −1 … −2 °C | lower the fixed flow, or switch thermoregulation on |
| ⏳ **Not enough data** | fewer than 24 steady hours, or outdoor temperatures too close together (< 4 °C apart) | wait | wait |

"In cold weather" means the coldest third of the hours, "mild" the warmest third. **Confidence** goes up with more hours and a wider range of outdoor temperatures. Under the verdict you see the median gap in cold and in mild weather and how much the burner ran in the cold hours.

### Warming up the house

Every time heating starts after **at least 1 h off**, with the rooms **at least 0.5 °C below** the thermostat target (typically in the morning after a night set-back), the integration measures how long the rooms take to reach the target. That gives **minutes per °C** at the outdoor temperature of the moment. It ignores warm-ups that rise less than 0.4 °C, and gives up after 4 h.

- **Each dot is one warm-up**: outdoor temperature (horizontal) and minutes per °C (vertical). Dots should go **up to the left**: the colder it is outside, the slower the house warms up.
- **Dashed line**: the fitted rule, used to predict the warm-up time at any outdoor temperature.
- **"34 min per °C at 3 °C outside"**: the rule applied to the current outdoor temperature.
- **"25 min to reach 21 °C from now"**: from the current room temperature to the thermostat target.

It needs a few warm-ups to be useful. If you keep the same temperature day and night there are fewer warm-ups to learn from.

**Pre-heat for a given time**: the `boiler_monitor.estimate_preheat` action returns when to start heating to reach a temperature at a given time. With a weather entity configured it uses the **forecast** outdoor temperature. See [the example](#example-pre-heat-for-the-morning) below.

### Burn vs outdoor

This chart answers one question: **how long must the boiler burn in a day, given how cold it was outside?**

- **Each orange dot is one full day**: average outdoor temperature (horizontal) and total burn time (vertical). Paler dots are older days. Today is not shown until it is over.
- **Dashed line**: the best straight line through the dots. It goes down to the right: the warmer it is outside, the less the boiler burns.
- **Green vertical line**: the **balance point**, where the line reaches zero burn time.

**The numbers below the chart:**

- **Balance point** (e.g. 13.7 °C): above this daily average outdoor temperature your house needs no heating. Sun, people and appliances keep it warm. For an ordinary house it is usually **14–17 °C**. Much higher (19–20 °C) means the house loses a lot of heat, or the curve is set too high and the boiler heats when it doesn't need to.
- **Minutes per degree-day** (e.g. 44): how long the boiler burns for each degree-day of cold. This is **the number to compare before and after a change**, because it is already corrected for the weather. **Lower is better.** It is calculated over the last 7 complete days.
- **R²**: how well the dots follow the line, from 0 to 1. Above 0.7 the balance point can be trusted. Below 0.5, wait a few more days.
- **n**: how many days the line is based on.

**What is a degree-day?** It measures how cold a day was: `18 °C − the day's average outdoor temperature` (0 if the result is negative).
- A day averaging 3 °C → 18 − 3 = **15 degree-days**
- A day averaging 13 °C → **5 degree-days**

With 44 min per degree-day, the 15 degree-day day needs 15 × 44 = 660 min = **11 h** of burning.

**Why 18 °C?** It is a convention, not something measured in your house. It is the base commonly used in Europe (Eurostat uses 18 °C too): at an average of 18 °C outside, a typical house needs no heating. Other standards use other bases (15.5 °C in the UK, 20 °C in some German norms). For comparing one week with another the exact base doesn't matter, as long as it stays the same. Your measured **balance point** is the base that actually fits your house.

| You see | It means |
|---|---|
| Dots close to the line | the house behaves predictably. Normal |
| One dot well **above** the line | that day used more than usual for the weather: open window, strong wind, guests, a higher room setting |
| One dot well **below** the line | less than usual: strong sun, nobody home, or an incomplete first day |
| New (solid) dots **below** the old (pale) ones | a recent change helped: less burning in the same weather |
| New dots **above** the old ones | you now burn more in the same weather. Check what changed |

> If the burner entity is a relay driven by a thermostat, "burn time" is really *heat-demand time*: the boiler may modulate or pause inside it. That is fine for comparing weeks, because it is measured the same way every day.

## Events, services and CSV log

### Events

| Event | Data |
|---|---|
| `boiler_monitor_short_cycle` | `entry_id`, `name`, `off_minutes` |
| `boiler_monitor_condensation_lost` | `entry_id`, `name`, `return` |
| `boiler_monitor_heating_ineffective` | `entry_id`, `name`, `rise` |
| `boiler_monitor_cycle_end` | `entry_id`, `name`, `burn_minutes`, `off_minutes_before`, `short_cycle`, `outdoor` |
| `boiler_monitor_regulation_changed` | `entry_id`, `name`, `mode`, `target` |
| `boiler_monitor_pressure_problem` | `entry_id`, `name`, `pressure`, `kind` (`low`/`high`) |

Ready-to-use automations (an actionable alert, a logbook entry per cycle, a daily summary) are in [`examples/automations.yaml`](examples/automations.yaml).

### Actions (services)

`boiler_monitor.reset_statistics` clears stored cycles and statistics. Pass `entry_id` to limit it to one boiler.

`boiler_monitor.estimate_preheat` returns how long the house needs to warm up, and when to start:

```yaml
action: boiler_monitor.estimate_preheat
data:
  target_temperature: 21   # optional, default: the thermostat target
  at: "07:00"              # optional, the next 07:00
response_variable: preheat
```

Response:

```yaml
target: 21.0
indoor: 19.2
outdoor: 1.0
outdoor_source: forecast   # or "now"
rate_min_per_degree: 34.0
minutes: 61
at: "2026-11-11T07:00:00+02:00"
start_at: "2026-11-11T05:59:00+02:00"
start_now: false
events: 14
```

#### Example: pre-heat for the morning

Night set-back to 18 °C, and 21 °C at exactly 07:00, starting earlier when it's colder:

```yaml
- alias: "Heating – morning pre-heat"
  triggers:
    - trigger: time_pattern
      minutes: "/5"
  conditions:
    - condition: time
      after: "03:00:00"
      before: "07:00:00"
    - condition: numeric_state
      entity_id: climate.termostat
      attribute: temperature
      below: 21
  actions:
    - action: boiler_monitor.estimate_preheat
      data:
        target_temperature: 21
        at: "07:00"
      response_variable: preheat
    - if:
        - condition: template
          value_template: "{{ preheat.start_now }}"
      then:
        - action: climate.set_temperature
          target:
            entity_id: climate.termostat
          data:
            temperature: 21
```

### CSV log

`/config/boiler_monitor/<name>.csv`, separated by `;`:

```
time;event;burn_min;off_min;outdoor;flow;return;indoor_avg;extra
2026-11-10 06:12:04;START;;24.5;1.8;58.2;44.1;20.31;
2026-11-10 06:29:40;STOP;17.6;;1.8;61.0;47.9;20.52;
2026-11-10 06:33:02;START;;3.4;1.8;55.3;46.0;20.55;
2026-11-10 06:33:02;SHORT_CYCLE;;3.4;1.8;55.3;46.0;20.55;
```

## How the numbers are calculated

- **Off-time / short cycles.** When the burner stops, the stop timestamp is stored on disk. At the next start, off-time = now − stored stop. A cycle that was already running when Home Assistant started is marked *partial* and never counts as a short cycle. *(The usual automation approach based on `last_changed` gives false short cycles after every restart.)*
- **Glitches.** Burns shorter than *Ignore burns shorter than* are removed completely: from the counters, from burn time and from off-time calculations.
- **Burn time** is accumulated per hour bucket and split exactly at hour boundaries, so daily totals are correct across midnight.
- **Condensing ratio.** Once a minute, while burning, the integration checks whether the return is at or below the threshold. Ratio = condensing minutes ÷ sampled burning minutes over the last 24 h. Each minute is judged against the threshold set at that moment, so after you change the threshold the ratio needs up to 24 h to catch up (or run `boiler_monitor.reset_statistics`). The sensor's attributes show the threshold in use, the minutes counted and the highest return seen while burning.
- **Heating effect.** At burner start it stores the average of the indoor sensors. After the delay it computes rise and rate (°C/h). If the burner cycles faster than the delay, the pending check is **kept**, not restarted, so it measures the whole heating period. *Heating ineffective* is raised only if the burner ran at least half of that period and the rooms are still below the thermostat target (when a thermostat is set). A short burn in mild weather is not judged. The alert clears by itself once the burner has been off for a whole check period.
- **Units.** Temperatures in °F or K and pressures in mbar, kPa, Pa or psi are converted to °C and bar using the entity's unit, so the thresholds in the options are always °C and bar. Climate attributes follow the unit system of Home Assistant.
- **Typical burn and pause** are medians, so one long burn or the pause over night does not hide short cycling.
- **Saving.** Statistics are kept in `.storage/boiler_monitor.<entry_id>` and written every 10 minutes and when Home Assistant stops (not every minute, to spare SD cards). A crash can lose at most the last 10 minutes.
- **Regression / balance point.** For each *complete* past day (≥ 20 h of samples) it computes `burn_hours = a + b · outdoor_avg` by least squares. Balance point = −a / b, the outdoor temperature at which predicted burn time is zero. It is shown only when the line can support it: at least 4 complete days, at least 3 of them with ≥ 15 min of burn, a falling line with R² ≥ 0.3, and a result between 0 and 25 °C. Otherwise the sensor is `unknown`, the card says *not reliable yet* and `regression.balance_reason` tells why (`few_days`, `weak_fit`, `out_of_range`). A nearly flat line, e.g. on mild days or while the neighbours' heating is still off, would otherwise cross zero at absurd values such as 258 °C.
- **Burn per degree-day** = Σ burn hours ÷ Σ max(0, 18 °C − outdoor_avg) over the last 7 complete days.
- **Flow vs target.** Every minute while burning, after the first 5 minutes of the burn: actual flow − target. In fixed mode, changes of the fixed setpoint are written to the CSV (`SETPOINT`), and every switch of the regulation mode too (`MODE`).
- **Heating curve.** The target and outdoor temperature are averaged per hour. Hours in weather-compensation mode are fitted with a straight line. It needs at least 6 hours spanning ≥ 3 °C outdoor. Use the same outdoor sensor the boiler uses (e.g. Ariston *Outside temp*) if you want the chart to match the boiler's own curve exactly.
- **Pressure** is sampled all year (also outside the heating season). The trend compares hourly averages, so heat-up swings are smoothed out.
- **Storage.** Cycles are kept for 7 days and hourly aggregates for 60 days, in `.storage/boiler_monitor.<entry_id>`. The large attributes (timeline, daily) are excluded from the recorder, so they don't bloat your database.

- **Comfort.** Every minute (in season) the room temperature and the thermostat target are averaged per hour, with the target's min and max. Steady hours (target unchanged, not the hour after a target increase) give one point: outdoor, rooms − target, burner share of the hour, short cycles. The verdict uses the median gap in the coldest and the warmest third of those hours over the last 14 days, the burner share in the cold hours and the short cycles in the mild ones. It needs ≥ 24 steady hours and ≥ 4 °C between the 10th and 90th percentile of outdoor temperature.
- **Comfort verdict.** The hours are split by outdoor temperature into a cold third and a mild third. The rules are checked in this order, and the first one that matches decides. The rooms are more than 0.5 °C below target (`GAP_COLD`) in both thirds: offset too low. Below target only in the cold third while the burner runs at least 80 % of the hour (`DUTY_FLAT_OUT`): slope too low. At least 0.3 short cycles per hour in the mild third (`SHORT_PER_HOUR`): offset too high. The rooms are more than 0.7 °C above target (`GAP_WARM`) in the mild third: offset too high, but only if the burner ran at least 10 % of those hours (`MIN_DUTY_FOR_OVERSHOOT`). More than 0.7 °C above target in the cold third with the burner on less than half the time: slope too high. After that, a clear trend of the gap with the outdoor temperature can still give slope too low or too high. Otherwise the curve is OK. Hours in which the burner did not run at all and the rooms were above target are left out of the gaps and of the trend: that heat came from the sun or from the people in the house, not from the boiler. The sensor's attributes show the rule that decided (`rule`) and how many such hours were left out (`excluded_sunny_hours`).
- **Burner unavailable.** If the burner entity becomes `unavailable` or `unknown` during a burn, the cycle is closed at that moment as *partial*, so burn time is counted only up to there. A `UNAVAILABLE` line is written to the CSV log. When the entity comes back, monitoring continues normally and the next start is never compared with that partial stop, so it cannot give a false short cycle. The seconds without a known burner state are counted per hour. Hours with more than 10 minutes of them (`MAX_NA_S_PER_HOUR`) are left out of the comfort points and of the heating curve, and they do not count towards the 20 hours a day needs to be *complete* for the balance point and the burn per degree-day.
- **Flow target sampling.** With *Sample flow target only while burning* on (the default), the target used for the heating curve is read only while the burner fires. Some boilers report 0, the minimum or a frozen value while idle, and that would bend the fitted line. Hours without any burn then have no point on the curve chart. Targets below 10 °C are always ignored.
- **Warm-up.** A warm-up starts when the burner comes on after ≥ 1 h off with the rooms ≥ 0.5 °C below target, and ends when the rooms reach target − 0.1 °C, when the burner stops, or after 4 h. Valid if the rooms rose ≥ 0.4 °C in ≥ 5 min. Minutes per °C vs outdoor is fitted with a straight line (needs 3 warm-ups ≥ 3 °C apart, otherwise the median is used). Predictions stay between half the fastest and 1.5× the slowest warm-up seen. Warm-ups are kept for 60 days and written to the CSV log (`HEATUP`).

## Using it to tune your heating curve

**The method:**
1. Write down **minutes per degree-day** and **condensing %** as they are now.
2. Change **one** thing, in small steps: curve slope ±0.1–0.2, offset ±1–2 °C, thermostat hysteresis, or pump speed.
3. Wait **5–7 days**, ideally with similar weather.
4. Compare. If minutes per degree-day went down and the rooms are still comfortable, keep the change.

**Which knob to turn**, based on room comfort:

| Symptom | Change |
|---|---|
| **Cold indoors when it's freezing**, fine when mild | **raise the slope** |
| **Too warm indoors when it's mild**, fine when freezing | **lower the offset** (shifts the whole line down) |
| **Always too cold**, whatever the weather | **raise the offset** |
| **Always too warm** | **lower the offset** |

**What the card tells you to fix:**

| What you see | Likely cause | What to try |
|---|---|---|
| Many short cycles, short burns (< 10 min) | Boiler minimum output > heat demand; curve too high in mild weather | Lower the curve **offset**; enable or extend the boiler's anti-cycling timer; with a thermostat relay, increase hysteresis or `min_cycle_duration` |
| Condensing ratio < 80 %, *Condensation lost* alerts | Flow temperature too high, or ΔT too small (pump too fast) | Lower the curve **slope**; reduce the pump speed so ΔT reaches ~15–20 °C |
| ΔT < 8 °C | Pump speed too high / bypass open | Lower the pump speed, check the bypass valve |
| *Heating ineffective* | Flow too low for the current outdoor temperature, TRVs closed, air in radiators | Raise the slope slightly, check TRVs, bleed radiators |
| Balance point well above 16 °C | Curve too high overall or high heat loss | Lower the offset. Check windows (or where the boiler is installed, e.g. an open balcony) |
| Real flow constantly 5 °C+ below target | Boiler can't reach the target (power limited, flow too high) | Check the pump speed and the max heating power setting |
| Real flow above target, many short cycles | Minimum modulation is higher than the demand | Lower the curve, or switch to weather compensation if you run a fixed flow |
| Fixed flow + short cycles in mild weather | Water much hotter than needed when it's mild | Switch automatic thermoregulation on |
| Pressure drops ~0.1 bar or more per week | Slow leak or a failing expansion vessel | Check radiator valves and fittings; have the expansion vessel checked |

## Example: ESPHome relay + DS18B20

A typical DIY setup: a Wemos D1 mini driving the boiler's thermostat contact through a relay, with DS18B20 probes clamped on the flow and return pipes.

```yaml
# ESPHome
one_wire:
  - platform: gpio
    pin: D4

sensor:
  - platform: dallas_temp
    address: 0x1234567890abcdef   # flow pipe
    name: "Boiler flow"
    update_interval: 30s
  - platform: dallas_temp
    address: 0xfedcba0987654321   # return pipe
    name: "Boiler return"
    update_interval: 30s

switch:
  - platform: gpio
    pin: D1
    name: "Boiler relay"
    id: boiler_relay
```

Then configure Boiler Monitor with `switch.boiler_relay` (state `on`), `sensor.boiler_flow` and `sensor.boiler_return`.
Tip: insulate the probe and the pipe together. A bare probe reads several degrees low.

## FAQ / troubleshooting

**The card says "Pick the Boiler Monitor status sensor".** Select the `sensor.<name>_status` entity, not one of the statistics sensors.

**The card isn't in the card picker / "Custom element doesn't exist: boiler-monitor-card".** The integration adds the card to **Settings → Dashboards → ⋮ → Resources** automatically (`/boiler_monitor/boiler-monitor-card.js?v=<version>`, type *JavaScript module*) and keeps the version up to date on every update. Check that the entry is there, then hard-refresh the browser (Ctrl+F5). In the companion app: Settings → Companion app → Debugging → **Reset frontend cache**, once. If you added the card manually in the past under another URL, delete that entry. In **YAML-mode** dashboards resources are read-only, so add it yourself:
```yaml
lovelace:
  resources:
    - url: /boiler_monitor/boiler-monitor-card.js
      type: module
```

**Balance point / per-degree-day stay `unknown`.** They need an outdoor sensor and at least 4 complete days (7 for per-degree-day) of data. The balance point also waits until burn time clearly follows the outdoor temperature (see *How the numbers are calculated*).

**My boiler also heats domestic hot water.** With a flame sensor, DHW draws look like short cycles. Use the heating-season entity, or point the integration at the heating relay / heat demand instead of the flame.

**Notifications don't arrive.** Check the logs for `notification via … failed`. The field takes either a service (`notify.mobile_app_x`) or an existing notify entity. Push alerts are limited to one per hour per alert type; events and binary sensors are never throttled.

**Where's the data stored?** In `.storage/boiler_monitor.<entry_id>` and, if enabled, in `/config/boiler_monitor/<name>.csv`.

## Development

```bash
python -m venv venv && . venv/bin/activate
pip install -r requirements_test.txt
pytest -q
```

The tests run the integration inside a real Home Assistant core with a simulated boiler. They cover cycles, short cycles, relay glitches, restarts (no false short cycles), condensation, the heating effect, season gating, `climate` entities, the outdoor regression, the CSV log and the reset service, plus the comfort verdict, an unavailable burner entity and the flow target sampling.

The card is plain JavaScript (no build step) in `custom_components/boiler_monitor/frontend/boiler-monitor-card.js`.

## License

MIT

### How the curve is recommended

For every steady hour (thermostat setting unchanged) in which the burner ran at least 15 % of the time, radiator output is taken as *duty × (water − room)^1.3* and the losses as proportional to *room − outdoor*. From that the integration works out how warm the water would have to be for the room to sit exactly at the setting with the burner on 90 % of the hour, and fits a line through those flow temperatures over the outdoor temperature.

- Rooms below the setting while the burner runs flat out → the recommended flow is higher.
- Rooms at the setting while the burner runs only part of the hour → the recommended flow is lower: the boiler would run longer at a lower temperature, which is what weather compensation is for.

On the boiler, change the slope by the factor shown, then the offset until its flow target at the current outdoor temperature matches the recommended line. Re-check after a few days.


### Hydraulic diagnostics

An optional `volume_flow_entity` accepts l/h, l/min or m³/h.

Status statistics include `volume_flow_lph` and
`hydraulic_power_kw`. The latter estimates water-side thermal
power from volume flow and flow/return temperature difference:

    P [kW] = flow [l/h] × delta T [K] × 1.163 / 1000

This approximation assumes water and representative temperature
measurements. It is not a calibrated heat meter and is not
automatically added to the energy totals.

Both volume flow and estimated hydraulic power are exposed
as dedicated Home Assistant measurement sensors. The hydraulic
power entity requires both flow and return temperature sources.
