# Database Assumptions and Configuration

This document describes the database schema and assumptions required by the project.

> **Note:** All data is read from the database — no JSON file is needed as input.
> Example Excel and JSON files are present in the `data_inputs` folder to illustrate how to fill the tables.

---

## Database Engine

PostgreSQL

---

## Table Overview

The tables below are grouped by purpose. Some tables are optional: they are only created when the corresponding resource type is included in the optimization (e.g. `hydrogen_data` is only created if hydrogen resources are used).

>**Note — Network Tables (unstable):** The tables in this section are still being
> defined and may change without notice. The documentation below tracks the current
> working schema and should not be treated as final.



| Group | Tables | Required                           |
|---|---|------------------------------------|
| DSO network | `dso_powerflow_input_data`, `dso_powerflow_nodes_input_data`, `dso_powerflow_node_profiles`, `dso_powerflow_lines_input_data` | No (only if power flow considered)                                |
| TSO network | `tso_powerflow_input_data`, `tso_powerflow_nodes_input_data`, `tso_powerflow_node_profiles`, `tso_powerflow_lines_input_data` | No (only if power flow considered)                                |
| DSO–TSO boundary | `dso_tso_boundary_input_data` | No (only if power flow considered) |
| Energy resources | `dso_resources_input_data` | Yes                                |
| Market prices | `day_ahead_market_prices` | Yes                                |
| Generation forecasts | `plant_forecast` | Yes (if PV or wind present)        |
| Timeseries measurements | `geothermal_data`, `hydrogen_data`, `biogas_data`, `biomass_data` | Yes (if the resources are present) |

**Timestamps and the target day.** All `timestamp` columns are `timestamp without time zone`
holding **UTC**. Every run uses one target day (`"date"` in `POST /optimize`, default: tomorrow
in UTC). The dated tables (`plant_forecast`, `geothermal_data`, `hydrogen_data`, `biogas_data`,
`biomass_data`, `day_ahead_market_prices`) are read only for
`[day 00:00, day+1 00:00)` UTC, so every series covers the same hours. A table may hold other
days (history, later forecasts); they are ignored.

Every series must have exactly `BIDDING_TIME` rows per resource for the day (96 at 15 minutes,
24 at 60). The values are power (kW) or rates (€/kWh, €/kW, ratios), not
energy per step. Any other number of rows for the day (e.g. hourly data with `BIDDING_TIME = 96`,
or an incomplete day) is rejected with HTTP 422 naming the resource or price, as is an optimized
resource or a price with no rows on the target day. The tables without a timestamp
(`electrical_load_data`, `hp_load_data`) must also hold `BIDDING_TIME` values per array.

---

## Energy Resources Table

### `dso_resources_input_data`

Describes all energy resources in the system. Each row corresponds to one resource.

Supported resource types: `PV`, `WindGenerator`, `Battery`, `CHP`, `Electrolyzer`, `FuelCell`, `HydrogenStorage`, `HydrogenLoad`, `GeoExchange`, `Boiler`.

Resources that are modeled but currently have no data: `HeatPump`, `ElectricalLoad`, `ThermalLoad`

| Column | Type | Description                                                                   |
|---|---|-------------------------------------------------------------------------------|
| resourcetype | varchar | Type of resource (see list above)                                             |
| resourceid | varchar [PK] | Unique resource identifier (replaces legacy `resourcenumber`)                 |
| cel_id | integer | Cell/zone the resource belongs to                                             |
| resourcenode | varchar | Node where the resource is connected                                          |
| reserves_participation | integer | 1 if resource participates in reserves, else 0                                |
| flexibility_range | real | Ratio of production available for reserves (0–1) — HeatPump, GeoExchange, CHP |
| losses | real | Losses (not mapped yet)                                                       |
| maximum_power | real | Installed capacity of non-storage resources, incl. PV and wind (kW). Caps the hourly profile/load; not a per-unit multiplier |
| maximum_capacity | real | Maximum storage capacity (kWh) — Battery, HydrogenStorage                     |
| minimum_capacity | real | Minimum storage capacity (kWh) — Battery, HydrogenStorage                     |
| initial_soc | real | Initial state of charge (kWh) — storage resources                             |
| maximum_charging_power | real | Maximum charging power (kW) — storage resources                               |
| maximum_discharging_power | real | Maximum discharging power (kW) — storage resources                            |
| efficiency_charging | real | Charging efficiency — Battery, HydrogenStorage                                |
| efficiency_discharging | real | Discharging efficiency — Battery, HydrogenStorage                             |
| efficiency | real | Conversion efficiency — Electrolyzer, FuelCell                                |
| efficiency_heat | real | Heat conversion efficiency — CHP, GeoExchange, Boiler                         |
| efficiency_electricity | real | Electricity conversion efficiency — CHP                                       |
| cop | real | Coefficient of performance — HeatPump                                         |
| p_min | real | Minimum active power output (kW)                                              |
| p_max | real | Maximum active power output (kW)                                              |
| q_min | real | Minimum reactive power output (kVAr)                                          |
| q_max | real | Maximum reactive power output (kVAr)                                          |

**Primary key:** `resourceid`

---

## Market Prices Table

### `day_ahead_market_prices`

Hourly market and reserve price signals used by the optimizer.

| Column                     | Type | Description                                   |
|----------------------------|---|-----------------------------------------------|
| timestamp                  | timestamp [PK] | Hour beginning                                |
| price_eur_per_kwh          | double precision | Day-ahead energy price (€/kWh)                |
| flex_up_eur_per_kw         | double precision | Upward reserve band price (€/kW), loaded as "Secondary band up" |
| flex_down_eur_per_kw       | double precision | Downward reserve band price (€/kW), loaded as "Secondary band down" |
| acti_flex_up_eur_per_kwh   | double precision | Upward reserve activation price (€/kWh), loaded as "Upward activation" |
| acti_flex_down_eur_per_kwh | double precision | Downward reserve activation price (€/kWh), loaded as "Downward activation" |
| bio_gas_per_kwh            | double precision | Biogas price (€/kWh)                          |
| biomass_eur_per_kwh        | double precision | Biomass price (€/kWh)                         |
| acti_ratio_up              | double precision | Upward activation ratio                       |
| acti_ratio_down            | double precision | Downward activation ratio                     |

**Primary key:** `timestamp`

---

## Forecast Table

### `plant_forecast`

PV and wind generation forecasts, one row per plant and time step (hourly or 15-minute).
Replaces the former `forecast_data` table (one `real[]` array per plant).

| Column | Type | Description |
|---|---|---|
| timestamp | timestamp [PK] | Start of the time step (UTC) |
| plant_id | [PK] | Plant identifier, equal to `resourceid` in `dso_resources_input_data` |
| value | double precision | Forecast generation (kW). Used as the profile, capped by `maximum_power` |
| lower | double precision | Lower bound of the forecast (not used by the optimizer) |
| upper | double precision | Upper bound of the forecast (not used by the optimizer) |

**Primary key:** `("timestamp", plant_id)`: one forecast value per plant and time step.

Both PV and wind generators read their profile from this table, matched by `plant_id` =
`resourceid`. The table may hold past and future days; only the target day is read.

---

## Resource Data Tables

These tables share a common structure. Each stores timestamped measurements from a specific device.

| Column | Type | Description |
|---|---|---|
| timestamp | timestamp [PK] | Measurement timestamp |
| device_id | integer [PK] | Device identifier |
| value | double precision | Measured value |

| Table | Resource type               |
|---|-----------------------------|
| `geothermal_data` | Geothermal heat consumption |
| `hydrogen_data` | Hydrogen load               |
| `biogas_data` | Biogas consumption          |
| `biomass_data` | Biomass consumption         |

**Primary key (all tables):** `(timestamp, device_id)`


**Resource identifier mapping:**

For all `(resource data tables)` above, device_id corresponds to resourceid in dso_resources_input_data.

For PV and wind generation, the `(plant_forecast)` table is used instead.
Its `(plant_id)` column serves as the resource identifier,
equivalent to `(resourceid)` in `(dso_resources_input_data)`.

`wind_data` is no longer read: wind profiles come from `plant_forecast`.

## Network Tables

> ⚠️ **Work in progress:** The schema for these tables is subject to change.
> This section reflects the current state and is updated as the design evolves.
> 
### `dso_powerflow_input_data` / `tso_powerflow_input_data`

Top-level grid configuration for the DSO and TSO power flow solvers.

| Column | Type | Description |
|---|---|---|
| s_base | real | Base apparent power (MVA) |
| is_transmission | real | Flag indicating transmission-level grid |

**Primary key:** `(ts, cel_id)`

---

### `dso_powerflow_nodes_input_data` / `tso_powerflow_nodes_input_data`

Static node (bus) data for the DSO and TSO networks.

| Column | Type | Description |
|---|---|---|
| node_id | varchar [PK] | Node identifier |
| node_type | integer | Bus type (PQ, PV, slack, etc.) |
| v_base | real | Base voltage (kV) |
| v_setpoint | real | Voltage setpoint (p.u.) |
| slack | boolean | True if this is the slack bus |
| gs | real | Shunt conductance (p.u.) |
| bs | real | Shunt susceptance (p.u.) |
| v_min | real | Minimum voltage (p.u.) |
| v_max | real | Maximum voltage (p.u.) |

**Primary key:** `node_id`

---

### `dso_powerflow_node_profiles` / `tso_powerflow_node_profiles`

Time-series power injection/absorption profiles per node.

> **Note:** If only net injected power is available and separate generation/load split is not possible, substitute `p_gen`, `q_gen`, `p_load`, `q_load` with `p_inj` and `q_inj`.

| Column | Type | Description |
|---|---|---|
| ts | timestamp | Timestamp |
| node_id | varchar | Node identifier (FK → nodes table) |
| p_gen | double precision | Active power generation (kW) |
| q_gen | double precision | Reactive power generation (kVAr) |
| p_load | double precision | Active power load (kW) |
| q_load | double precision | Reactive power load (kVAr) |

**Primary key:** `(ts, node_id)`

---

### `dso_powerflow_lines_input_data` / `tso_powerflow_lines_input_data`

Static line and transformer data for the DSO and TSO networks.

| Column | Type | Description |
|---|---|---|
| line_id | varchar [PK] | Line identifier |
| from_node | varchar | Origin node |
| to_node | varchar | Destination node |
| r | real | Resistance (p.u.) |
| x | real | Reactance (p.u.) |
| b_charging | real | Charging susceptance (p.u.) |
| s_max | real | Maximum apparent power (MVA) |
| status | boolean | Line in service (true) or out (false) |
| transformer | boolean | True if element is a transformer |
| ratio | real | Transformer tap ratio |
| r_min | real | Minimum tap ratio |
| r_max | real | Maximum tap ratio |
| n_tap_pos | integer | Number of tap positions |
| vmag_reg | integer | Voltage magnitude regulation flag |

**Primary key:** `line_id`

---

### `dso_tso_boundary_input_data`

Lines that connect the DSO and TSO networks at the boundary. Uses the same column structure as the line tables above.

| Column | Type | Description |
|---|---|---|
| line_id | varchar [PK] | Line identifier |
| from_node | varchar | Origin node (may belong to DSO or TSO) |
| to_node | varchar | Destination node (may belong to DSO or TSO) |
| r | real | Resistance (p.u.) |
| x | real | Reactance (p.u.) |
| b_charging | real | Charging susceptance (p.u.) |
| s_max | real | Maximum apparent power (MVA) |
| status | boolean | Line in service |
| transformer | boolean | True if element is a transformer |
| ratio | real | Transformer tap ratio |
| r_min | real | Minimum tap ratio |
| r_max | real | Maximum tap ratio |
| n_tap_pos | integer | Number of tap positions |
| vmag_reg | integer | Voltage magnitude regulation flag |

**Primary key:** `line_id`

---
