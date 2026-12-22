# Multi-Energy Optimization Model

Schedules a portfolio of energy resources for one day at minimum cost.

You give it a set of resources (PV, wind, batteries, CHP, boilers, heat pumps, hydrogen
equipment, loads, EV clusters, ...) and the day's prices. It decides, for every time step of the
day, how each resource runs and what the portfolio buys or sells in the electricity, gas and
biomass markets, plus how much upward and downward reserve it offers in the electricity
reserves market. Heat and hydrogen balances are respected, and grid power flow can be added.

The model is written in [Pyomo](https://www.pyomo.org/) and solved with
[HiGHS](https://highs.dev/) by default (`SOLVER` in `config.py`; Ipopt is the alternative).

**Related docs:** database schema in [README_DATABASE.md](README_DATABASE.md), design decisions in
[DECISIONS.md](DECISIONS.md).

## Contents

1. [What it does](#1-what-it-does)
2. [Key concepts](#2-key-concepts)
3. [Quick start A: Excel run (no database)](#3-quick-start-a-excel-run-no-database)
4. [Quick start B: API with Docker](#4-quick-start-b-api-with-docker)
5. [Using the API](#5-using-the-api)
6. [Reserves and cost](#6-reserves-and-cost)
7. [EV clusters (datafev)](#7-ev-clusters-datafev)
8. [Recipes](#8-recipes)
9. [Results](#9-results)
10. [Configuration](#10-configuration)
11. [Development](#11-development)
12. [Limitations, future work, authors](#12-limitations-future-work-authors)

---

## 1. What it does

**Inputs**
- **Resources:** generators, loads, storage, and converters between electricity, heat, gas,
  biomass and hydrogen. Each has a type, a capacity, a node and a CEL (local energy community).
- **Time series for one day:** PV and wind forecasts, loads, and other profiles, each with exactly
  `BIDDING_TIME` steps (24 hourly or 96 quarter-hour). Nothing is resampled.
- **Prices:** electricity, gas, biomass, and reserve band and activation prices.
- **EV clusters (optional):** charging power and reserve capability per cluster, forecast by the
  external **datafev** service.

**Outputs**
- The **total cost** of the day (negative = net revenue).
- Per step: the portfolio's **bids** (electricity, gas and biomass bought or sold, and reserves
  offered) and their cost.
- Per resource and step: how it runs (power, heat, state of charge, reserves, ...).
- The same results **per CEL**.

**Two ways to run it**

| | Input | Entry point | Output | Needs |
|---|---|---|---|---|
| **Excel run** (try it, local studies) | Excel file in `project/data_inputs/` | `project/main.py` | Excel file in `project/data_outputs/` | Python + HiGHS |
| **API** (normal use) | PostgreSQL database, plus datafev for EVs | FastAPI app `services/app.py`, in Docker | JSON response, plus Excel file in `project/data_outputs/` | Docker, database access |

```mermaid
flowchart LR
    DB[("PostgreSQL<br/>resources, series, prices")] --> M
    XL["Excel input file"] --> M
    DF["datafev<br/>(EV clusters, optional)"] --> M
    M["Pyomo model<br/>solved with HiGHS"] --> J["JSON response<br/>(API)"]
    M --> O["Excel results file"]
```

---

## 2. Key concepts

| Term | Meaning |
|---|---|
| CEL | Local energy community: the group a resource belongs to (`Cel` / `cel_id`). Results are also summed per CEL |
| step / `"Hour"` | One of the `BIDDING_TIME` time steps of the day (24 or 96), numbered `1 … BIDDING_TIME` from 00:00 UTC. With 96 steps each "Hour" is a quarter-hour |
| `P_E` | Net electricity of the portfolio in a step: positive = bought, negative = sold |
| `P_G`, `P_biomass` | Gas and biomass bought in a step |
| `U_E` / `D_E` | Total upward / downward reserve offered in a step (`U` / `D` for one resource) |
| band | Reserve capacity offered, paid per kW |
| activation | The part of the reserve expected to be used, priced per kWh |
| ratio | Constraint `U = ratio × D` linking upward and downward reserve ([6](#6-reserves-and-cost)) |
| fixed input | A resource whose values are given, not optimized. Today, only EV clusters |

**Signs**
- Electricity output of a resource: **positive = consumes** (loads, battery charging, EV
  charging), **negative = produces** (PV, wind, CHP, battery discharging). `P_E` is their sum.
- Cost: **positive = cost, negative = revenue**.

**Units.** The model has been tested with kW, kWh and €/kWh (reserve band prices in €/kW). MW,
MWh and €/MWh work too, as long as *every* input uses the same scale. Set `POWER_UNIT` in
`config.py` (`"kW"` or `"MW"`) to match: it only changes the column labels, not the model.

---

## 3. Quick start A: Excel run (no database)

This is the fastest way to see the model work. It needs no database, datafev or Docker.

**1. Install Python 3.10+ and the requirements**

```bash
git clone https://gitlab.inesctec.pt/cpes/european-projects/crete-valley/t43-resources-modelling.git
cd t43-resources-modelling
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

This also installs HiGHS (the `highspy` package), the default solver: nothing else to install.
Only if you set `SOLVER = "ipopt"` do you need Ipopt on your `PATH` (on Debian/Ubuntu:
`apt-get install coinor-ipopt`).

**2. Set `BIDDING_TIME = 24` in `project/config.py`**

The example file has 24 hourly steps, and inputs are never resampled. With the default 96
the run fails with `Profile length 24 does not match bidding time 96`.

> ⚠️ `config.py` is shared with the API. **Set `BIDDING_TIME` back to `96` before building the
> Docker image.**

**3. Run it** from the repository root:

```bash
(cd project && PYTHONPATH=.. python main.py)
```

```powershell
Push-Location project; $env:PYTHONPATH = ".."; python main.py; Pop-Location
```

The result is written to `project/data_outputs/` (file names in [9.2](#92-excel-files)) and the log
to `project/logs.log`. Reserve mode and ratio come from `config.py`.

**Input files.** `CELL_NAME` in `config.py` selects
`project/data_inputs/data_inputs_<CELL_NAME>.xlsx`:

| File | `CELL_NAME` | Steps | Status |
|---|---|---|---|
| `data_inputs_resources_example2.xlsx` | `"resources_example2"` (default) | 24 | ✅ Works with `BIDDING_TIME = 24`, with and without reserves |
| `data_inputs_resources_example.xlsx` | `"resources_example"` | 1 | Only with `BIDDING_TIME = 1` |
| `data_inputs_powerflow_example.xlsx` | `"powerflow_example"` | 1 | Only with `BIDDING_TIME = 1` and `POWERFLOW = 0`; infeasible with `POWERFLOW = 1` |

**Writing your own input file.** Sheets:
- `Energy resources`: one row per resource, with the columns in `COLUMN_MAPPING` (`config.py`).
- Profile sheets: `PV generation`, `Wind generation`, `Electrical loads`, `Thermal loads`,
  `HP loads`, `CHP`, `Boiler`, `GeoExchange`, `Hydrogen loads`, ...
- `Prices`.
- Grid sheets (`Grid DSO`, `Nodes DSO`, `Lines DSO`, ..., `Line Connect`) for power flow runs.

> ⚠️ **`Maximum power` is the installed capacity in kW, not a per-unit multiplier.** Profiles are
> in kW, and each step is capped at the capacity:
>
> | Resource | Cap per step |
> |---|---|
> | PV, WindGenerator | `P ≤ min(profile[t], Maximum power)` |
> | Boiler | `P = min(load[t], Maximum power)` |
> | HeatPump | `heat = min(load[t], COP × Maximum power)` |
> | GeoExchange | `heat = min(load[t], Efficiency heat × Maximum power)` |
> | CHP | `P ≤ load[t]` and `P ≤ Maximum power` |
>
> Older files with `Maximum power = 1` for PV (per-unit profiles) now cap PV at 1 kW. Wind
> profiles are power in kW, not wind speed; the `Wind begin`, `Wind max` and `Wind shutdown`
> columns are no longer used.

---

## 4. Quick start B: API with Docker

### 4.1 Prerequisites

- Docker.
- Network access to a PostgreSQL database with the schema in
  [README_DATABASE.md](README_DATABASE.md), and its credentials.
- Only for EV requests: network access to a datafev server.

### 4.2 Configure `.env`

Copy `.env.example` to `.env` and fill it in:

| Variable | Meaning |
|---|---|
| `HOST`, `DATABASE`, `USER`, `PASSWORD` | PostgreSQL server, database name and credentials |
| `DATAFEV_URL` | Base URL of datafev, e.g. `https://datafev.example.org:8000` (no path). Leave empty if you don't use EVs |
| `LOG_LEVEL` | `DEBUG`, `INFO` (default), `WARNING` or `ERROR`. `DEBUG` also logs the full datafev response and the full input JSON |

> **Don't use `localhost`** for `HOST` or `DATAFEV_URL`: inside the container it means the
> container itself. Use the server's hostname or IP. For services on your own PC, see
> [4.5](#45-local-development).

`.env` is read when the container starts and is never copied into the image.

**datafev** is only called for requests with `"ev"`, so `DATAFEV_URL` can stay empty without EVs.
There is no default value.

| `DATAFEV_URL` | EV request returns |
|---|---|
| Unset or empty | **503** `"datafev is not configured: set the DATAFEV_URL environment variable ..."`. A warning is also logged at startup |
| Wrong host, server down, malformed URL, or an error response from datafev | **502** `"datafev call failed at <DATAFEV_URL>: ..."` |
| Server doesn't accept the connection within 10 s (e.g. a firewall drops it) | **502** (`ConnectTimeout`). Once connected, datafev has up to 300 s to answer |

**Database.** A connection attempt gives up after 10 s, and the first failed connection stops the
request: an unreachable `HOST` returns 503 (`"Cannot connect to the database: ..."`) after at most
about 10 s, and a refused connection or wrong credentials at once. Other load errors don't stop
the request: a missing optional table is skipped with a warning.

### 4.3 Build and run

```bash
docker build -t fastapi-app .
docker run -d --rm --name fastapi-container -p 8000:8000 --env-file .env fastapi-app
```

Check that it's running: open **http://localhost:8000/docs** (FastAPI's interactive docs). Follow
the log with `docker logs -f fastapi-container`; stop it with `docker stop fastapi-container`.

| You changed | To apply it |
|---|---|
| `.env` | Restart the container (stop, then `docker run` again) |
| `project/config.py` or any code | **Rebuild the image**, then restart. `config.py` is copied into the image at build time |

The image is `python:3.10-slim` with HiGHS (`highspy`, from `requirements.txt`) and Ipopt
(`coinor-ipopt`) installed, and runs as a non-root user. At runtime the app writes only the Excel
results in `project/data_outputs/`, `logs.log` in `/app`, and the solver's temporary files in
`/tmp`.

### 4.4 First request

Pick a day that has data in the database. Without `date`, the API optimizes **tomorrow (UTC)**,
which usually has no data in a test database.

```bash
curl -X POST http://localhost:8000/optimize -H "Content-Type: application/json" \
     -d '{"date": "2022-01-08"}'
```

```powershell
$r = Invoke-RestMethod -Method Post -Uri http://localhost:8000/optimize `
  -ContentType "application/json" -Body '{"date": "2022-01-08"}'
$r.cost; $r.cost_breakdown; $r.reserves
```

A successful response looks like this:

```json
{"cost": 2134.909, "cost_breakdown": {"portfolio": 2134.909, "ev": 0.0}, "run_time": 0.825,
 "reserves": {"mode": "none", "ratio": null}, "results": {"Bids": [...], "CEL_Breakdown": [...], "PV": [...], ...}}
```

`cost` is the day's total cost (negative = net revenue). `results` holds one table per resource
type, plus `Bids` and `CEL_Breakdown` ([9](#9-results)). An Excel copy is written to
`project/data_outputs/` inside the container.

More examples: [8. Recipes](#8-recipes).

### 4.5 Local development

This section is only for running everything on one PC. In deployments, the database and datafev
are remote servers.

**datafev in another container on the same PC.** Join datafev's Docker network and address it by
container name. datafev usually takes host port 8000, so publish the app on **8001**:

```bash
docker network ls    # find datafev's network
docker run -d --rm --name fastapi-container -p 8001:8000 --network <datafev_network> \
  --env-file .env -e DATAFEV_URL=http://datafev-flex:8000 fastapi-app
```

Call the app at `http://localhost:8001`. `DATAFEV_URL` keeps port `8000` because that is datafev's
port *inside* the Docker network.

**Database or datafev on a port of your PC.** Use `host.docker.internal` instead of `localhost`
(e.g. `HOST=host.docker.internal`). Docker Desktop provides this name; on Linux add
`--add-host=host.docker.internal:host-gateway` to `docker run`. The service must listen on an
address the container can reach (e.g. `0.0.0.0`).

**API without Docker.** After the Python setup in [3](#3-quick-start-a-excel-run-no-database):

```bash
uvicorn services.app:app --port 8000
```

Here `localhost` is your PC, so `HOST=localhost` works. Watch out: `python-dotenv` does not
override variables already set in your shell, and `USER` (and sometimes `HOST`) are usually set.
Check with `echo $USER $HOST` and `unset USER HOST` if needed.

---

## 5. Using the API

### 5.1 Endpoints

| Endpoint | Optimizes | Target date | Reserve settings |
|---|---|---|---|
| `POST /optimize` | Resources chosen in the body (all if `{}` or no body) | `date`, default tomorrow (UTC) | `config.py`, or the body's `reserves` |
| `GET /optimize` | All resources | Tomorrow (UTC) | `config.py` |

All endpoints return the same response ([5.5](#55-response)). Only one optimization runs at a
time; a second request waits.

### 5.2 Request body (`POST /optimize`)

All fields are optional. A list that is present must be non-empty with no blank values. Unknown
fields are rejected.

| Field | Type | Meaning |
|---|---|---|
| `resource_ids` | list of strings/integers | Select by `Resource_Id` |
| `resource_types` | list of strings | Select by `ResourceType` (a type in `REQUIRED_FIELDS_BY_TYPE`, e.g. `PV`, `CHP`, `Boiler`) |
| `cel_ids` | list of strings/integers | Select by `Cel` |
| `date` | `"YYYY-MM-DD"` | UTC day to optimize. Default: tomorrow |
| `reserves` | object | Reserve mode and ratio for this request ([6.4](#64-per-request-override-reserves)) |
| `ev` | object | Add EV clusters from datafev ([7.2](#72-requesting-evs-ev)) |

### 5.3 Which resources are selected

```
selected = resource_ids ∪ (resources matching resource_types AND cel_ids)
```

- No filters: all resources.
- Several values in one filter: any of them (`["PV", "CHP"]` = all PV and all CHP).
- `resource_types` and `cel_ids` together: both must match (`PV` in CEL `4`). A missing filter
  doesn't restrict.
- `resource_ids` is added on top.
- IDs and CELs are compared as text: `3` and `"3"` are the same.

An unknown ID, type or CEL, or a selection that matches nothing, returns 422.

### 5.4 Date and time steps

All series are taken from the same UTC day (`date` 00:00 to 24:00). If a selected resource or a
price has no data that day, the request returns 422 naming it, e.g.
`"Error initialising resource 12: no 'PV generation' data on 2026-11-28 (UTC)"`.

Every series (prices, profiles and EV clusters) must have exactly `BIDDING_TIME` steps. Nothing is
resampled: a series with another length returns 422 naming it, e.g.
`"Error initialising resource 12: 'profile': found 24 time steps, expected BIDDING_TIME=96"` or
`"price 'Energy': found 24 time steps, expected BIDDING_TIME=96"`. Prices are always checked;
series of resources that are not optimized are not. With `BIDDING_TIME = 96`, every database
table must therefore be quarter-hourly.

Results have no timestamps: rows are numbered `"Hour": 1 … BIDDING_TIME` from 00:00 UTC.

### 5.5 Response

| Field | Meaning |
|---|---|
| `cost` | Total cost of the day (the solver's objective). Negative = net revenue |
| `cost_breakdown` | `portfolio` (optimized resources) and `ev` (EV clusters, `0` without them) |
| `run_time` | Solve time in seconds |
| `reserves` | Reserve settings actually used: `{"mode": ..., "ratio": ...}` |
| `results` | One table per key ([9.1](#91-json-results)) |

Numbers are rounded to 3 decimals; values below 1e-6 in absolute value become `0.0`.

### 5.6 Errors

Errors raised by the service return `{"detail": {"message": ..., ...}}`. Solver failures also
include `termination_condition` and `solver_status` (`null` if the solver returned nothing), and
500s include a `hint`:

```json
{"detail": {"message": "Model did not converge. Solver status: warning, Termination: maxIterations",
            "termination_condition": "maxIterations", "solver_status": "warning",
            "hint": "This can be caused by an infeasible resource selection."}}
```

FastAPI's own validation errors (wrong body shape, e.g. `"cel_ids": []` or
`"reserves": {"ratio": 0}`) are also 422, but `detail` is a list.

| Code | Cause |
|---|---|
| 422 | Invalid body, or unknown / empty resource selection |
| 422 | Resource selection or `ev` with `POWERFLOW = 1` |
| 422 | A resource can't be read, has no data on the date, or has a series without exactly `BIDDING_TIME` steps |
| 422 | Invalid or missing prices |
| 422 | `ev.planning_start` / `planning_end` on another day than `date` or off the time grid |
| 422 | `reserves.ratio` set while the mode is `"none"` |
| 422 | Model infeasible |
| 500 | Other solver failure (iteration limit, solver error, solver not found) |
| 502 | datafev unreachable (wrong host, down, malformed URL, 10 s connect timeout) or invalid response |
| 503 | `DATAFEV_URL` not set (EV request); datafev and the database are not called |
| 503 | Database unreachable or wrong credentials (`"Cannot connect to the database: ..."`); gives up after ~10 s |

---

## 6. Reserves and cost

### 6.1 Reserve modes

| Mode | Meaning |
|---|---|
| `"reserves"` | The portfolio sells upward and downward reserve: band and activation |
| `"none"` | No reserve market |

The mode applies to the whole run: `SYSTEM_RESERVES_PARTICIPATION` in `config.py` (`1` / `0`), or
the request's `reserves.mode`. A resource then takes part only if its own
`Reserves participation` is `1`. EV clusters always take part, with fixed values.

### 6.2 Band and activation

In every step the portfolio offers upward reserve `U_E` and downward reserve `D_E`:
- **Band:** paid per kW offered (`Secondary band up` / `Secondary band down`). Revenue, both
  directions.
- **Activation:** the expected used part (`Ratio up` / `Ratio down`), priced with
  `Upward activation` / `Downward activation`. Upward activation is revenue, downward activation is
  a cost.

### 6.3 Up/down ratio

`U = ratio × D` in every step, for the **optimized** resources (EV clusters excluded). Set by
`RATIO_UPWARD_DOWNWARD_RESERVE` (default `2`) or the request's `reserves.ratio`. `None` / `null`
means no constraint. Not used with mode `"none"`.

Don't confuse it with `Ratio up` / `Ratio down`, which are price series for activation.

### 6.4 Per-request override (`reserves`)

| Field | Values | If left out |
|---|---|---|
| `mode` | `"reserves"` or `"none"` | From `SYSTEM_RESERVES_PARTICIPATION` |
| `ratio` | Number > 0, or `null` (no constraint) | `RATIO_UPWARD_DOWNWARD_RESERVE` |

- Leaving out `ratio` (use `config.py`) is different from `"ratio": null` (no constraint).
- Setting `ratio` while the mode is `"none"` returns 422.
- `"mode": null`, a ratio ≤ 0, or a ratio as a string or boolean return 422.
- `"mode": "flexibility"` returns 422: that market has been removed.
- Only `POST /optimize` accepts `reserves`; `GET /optimize` uses `config.py`.

The response's `reserves` shows what was used; `ratio` is always `null` with mode `"none"`.

### 6.5 Cost formula

`cost` is the objective the solver minimizes: the sum over steps of `P_total_bidding (€)`, plus
power flow penalties when `POWERFLOW = 1`. Per step:

```
f = λE·E·Δt − λB·(U + D) + (λD,E·φD·D − λU,E·φU·U)·Δt
```

As computed (`aggregate_all_bids` in `project/optimization/bidding.py`; same formulas in
`_step_costs` in `project/save_results.py`):

```
P_electricity(€) = Energy[t] × P_E[t] × IC
P_gas(€)         = Gas[t] × P_G[t] × IC
P_biomass(€)     = Biomass[t] × P_biomass[t] × IC
P_reserves(€)    = −( Secondary band up[t] × U_E[t] + Secondary band down[t] × D_E[t] )
                   + ( Downward activation[t] × Ratio down[t] × D_E[t]
                       − Upward activation[t] × Ratio up[t] × U_E[t] ) × IC      (mode "reserves")
P_reserves(€)    = 0                                                            (mode "none")
P_total_bidding (€) = P_electricity(€) + P_reserves(€) + P_gas(€) + P_biomass(€)
```

| Symbol | In the code | Database column |
|---|---|---|
| λE | `Energy[t]`, `Gas[t]`, `Biomass[t]` (€/kWh) | `price_eur_per_kwh`, `bio_gas_per_kwh`, `biomass_eur_per_kwh` |
| E | `P_E[t]`, `P_G[t]`, `P_biomass[t]` (kW) | model variables |
| λB | `Secondary band up[t]`, `Secondary band down[t]` (€/kW) | `flex_up_eur_per_kw`, `flex_down_eur_per_kw` |
| U, D | `U_E[t]`, `D_E[t]` (kW, EV values included) | model variables |
| λU,E, λD,E | `Upward activation[t]`, `Downward activation[t]` (€/kWh) | `acti_flex_up_eur_per_kwh`, `acti_flex_down_eur_per_kwh` |
| φU, φD | `Ratio up[t]`, `Ratio down[t]` | `acti_ratio_up`, `acti_ratio_down` |
| Δt | `INTERVAL_COMPENSATION` (`IC`) = `24 / BIDDING_TIME` hours | `config.py` |

Note that band is **not** multiplied by Δt. `tests/test_reserve_cost_sign.py` checks the sign of
all four reserve terms.

### 6.6 `cost_breakdown`

- `ev`: the EV clusters' share (energy and reserves, priced like any resource).
- `portfolio` = `cost` − `ev`.

`portfolio` comes from the solver objective, so it carries the solver tolerance: HiGHS's
defaults (feasibility 1e-7, relative MIP gap 1e-4), or `tol` 1e-3 with Ipopt
([10](#10-configuration)). Values are rounded separately, so `portfolio + ev` equals `cost` up to
rounding.

---

## 7. EV clusters (datafev)

### 7.1 What they are

**datafev** is an external service that forecasts EV clusters: for each cluster and step, the
charging power and the upward and downward reserve it can offer. The API calls it only for
requests with `"ev"`.

EV clusters are **fixed inputs, not optimized**: the optimizer has no EV variables.
- They count in every total and cost (`P_E`, `U_E`, `D_E`, `CEL_Breakdown`, `cost`).
- They are **not** part of the up/down ratio. Their reserves are added as given, even if they
  don't follow the ratio.
- With mode `"none"` they offer no reserves, but their power still counts.
- So they don't change how the other resources run: those results are the same as without `"ev"`.

EVs only come from datafev: a request with `"ev"` is the only way to add them, and without it the
run has no EVs. No EV data is read from the database; `ElectricVehicle` rows in the resources
table are ignored, with a warning naming them.

### 7.2 Requesting EVs (`ev`)

```json
{"date": "2022-01-08", "ev": {"cel_id": 3}}
```

| Field | Required | Meaning |
|---|---|---|
| `cel_id` | yes | CEL given to every cluster. Clusters are summed with the database resources of that CEL; a new CEL gives an EV-only CEL |
| `planning_start` | no | Sent to datafev (UTC). Default: `date` 00:00:00 |
| `planning_end` | no | Sent to datafev (UTC). Default: last step of `date` (23:45:00 at 15 min, 23:00:00 at 60) |
| `time_step_minutes` | no | Default: `24 * 60 / BIDDING_TIME`. Any other value returns 422 before datafev is called |

- `"ev"` alone turns EVs on for this request; there is no setting for it in `config.py`. Requires
  `POWERFLOW = 0`, otherwise 422 (before datafev is called).
- If `planning_start` is given without `date`, its day becomes the target date. If both are given,
  the window must be on `date`.
- The clusters are added on top of the selected resources: `{"ev": {...}}` alone means all
  resources plus EVs.
- Results: `results["EV cluster"]`, one row per cluster and step.

### 7.3 datafev contract

**Request:** `POST <DATAFEV_URL>/v1/compute_forecasts` with
`{"planning_start", "planning_end", "time_step_minutes"}` (`cel_id` is not sent). Timeouts: 10 s to
connect, 300 s for the answer.

**Response:** a JSON object with a `cluster_forecasts` list (otherwise 502). From each entry:

| datafev field | Used as |
|---|---|
| `cluster_id` | `Resource_Id` of the cluster |
| `timestamp` | Position on the grid `planning_start`, `+ time_step_minutes`, …, `planning_end` (UTC offsets converted) |
| `cluster_power_kW` | Power profile (positive = charging) |
| `upward_capability_kW` | Upward reserve profile |
| `downward_capability_kW` | Downward reserve profile |

`connected_evs` and `charging_schedules` are not used. datafev's full response is logged only at
`LOG_LEVEL=DEBUG`.

### 7.4 How datafev data is placed on the grid

- Steps datafev doesn't return (no EVs connected) are 0 kW for power and both reserves.
- A gap between a cluster's first and last row is also 0, with a warning.
- Rows off the grid are dropped (warning). Duplicate timestamps: the last row wins. `null` = 0.
- The grid must have exactly `BIDDING_TIME` steps (15 min → 96, 60 min → 24). The default window
  always does. Another step size returns 422 before datafev is called; a partial window returns
  422 after it, naming the cluster.
- A `planning_end` off the grid returns 422 before datafev is called. A non-date timestamp from
  datafev returns 502.
- Every cluster gets node `EV_DATAFEV_NODE` (`"datafev"`), a label, not a grid node.

### 7.5 Removed: `/optimize_with_forecast`

This legacy endpoint has been removed. Send the same fields under `"ev"` in `POST /optimize`:
`{"cel_id": 3, "planning_start": ...}` becomes `{"ev": {"cel_id": 3, "planning_start": ...}}`.

---

## 8. Recipes

Replace `2022-01-08` with a day that has data (without `date`, the API uses tomorrow, UTC), and the port with `8001` if you published the app
there ([4.5](#45-local-development)). The request fields are in [5.2](#52-request-body-post-optimize), the
`reserves` options in [6.4](#64-per-request-override-reserves) and the `ev` options in
[7.2](#72-requesting-evs-ev).

**All resources.** Sending no `resource_ids`, `resource_types` or `cel_ids` runs all resources.
The four recipes below cover each combination of EVs and reserves. All four set `"reserves"`
explicitly, so the result doesn't depend on `config.py`; without `"reserves"`, the mode comes from
`config.py`. The EV recipes need `DATAFEV_URL` set and `POWERFLOW = 0`.

**Linux / macOS / Git Bash**

```bash
URL=http://localhost:8000/optimize
H='Content-Type: application/json'

# All resources, no EVs, no reserves
curl -X POST $URL -H "$H" -d '{"date": "2022-01-08", "reserves": {"mode": "none"}}'

# All resources, no EVs, with reserves
curl -X POST $URL -H "$H" -d '{"date": "2022-01-08", "reserves": {"mode": "reserves"}}'

# All resources + EV clusters in CEL 3, no reserves (needs DATAFEV_URL, POWERFLOW = 0)
curl -X POST $URL -H "$H" -d '{"date": "2022-01-08", "ev": {"cel_id": 3}, "reserves": {"mode": "none"}}'

# All resources + EV clusters in CEL 3, with reserves (needs DATAFEV_URL, POWERFLOW = 0)
curl -X POST $URL -H "$H" -d '{"date": "2022-01-08", "ev": {"cel_id": 3}, "reserves": {"mode": "reserves"}}'

# Only the resources in CEL 3
curl -X POST $URL -H "$H" -d '{"date": "2022-01-08", "cel_ids": ["3"]}'

# PV and CHP resources in CEL 3
curl -X POST $URL -H "$H" -d '{"date": "2022-01-08", "resource_types": ["PV", "CHP"], "cel_ids": ["3"]}'

# Reserves market, upward and downward reserve independent
curl -X POST $URL -H "$H" -d '{"date": "2022-01-08", "reserves": {"mode": "reserves", "ratio": null}}'
```

**Windows PowerShell**

Use `Invoke-RestMethod`: `curl.exe` in PowerShell doesn't pass the JSON quotes through correctly.
The response comes back as an object (`$r.cost`, `$r.cost_breakdown`, `$r.reserves`,
`$r.results.Bids`, ...).

```powershell
$URL = "http://localhost:8000/optimize"

# All resources, no EVs, no reserves
$r = Invoke-RestMethod -Method Post -Uri $URL -ContentType "application/json" `
  -Body '{"date": "2022-01-08", "reserves": {"mode": "none"}}'

# All resources, no EVs, with reserves
$r = Invoke-RestMethod -Method Post -Uri $URL -ContentType "application/json" `
  -Body '{"date": "2022-01-08", "reserves": {"mode": "reserves"}}'

# All resources + EV clusters in CEL 3, no reserves (needs DATAFEV_URL, POWERFLOW = 0)
$r = Invoke-RestMethod -Method Post -Uri $URL -ContentType "application/json" `
  -Body '{"date": "2022-01-08", "ev": {"cel_id": 3}, "reserves": {"mode": "none"}}'

# All resources + EV clusters in CEL 3, with reserves (needs DATAFEV_URL, POWERFLOW = 0)
$r = Invoke-RestMethod -Method Post -Uri $URL -ContentType "application/json" `
  -Body '{"date": "2022-01-08", "ev": {"cel_id": 3}, "reserves": {"mode": "reserves"}}'

# Only the resources in CEL 3
$r = Invoke-RestMethod -Method Post -Uri $URL -ContentType "application/json" `
  -Body '{"date": "2022-01-08", "cel_ids": ["3"]}'

# PV and CHP resources in CEL 3
$r = Invoke-RestMethod -Method Post -Uri $URL -ContentType "application/json" `
  -Body '{"date": "2022-01-08", "resource_types": ["PV", "CHP"], "cel_ids": ["3"]}'

# Reserves market, upward and downward reserve independent
$r = Invoke-RestMethod -Method Post -Uri $URL -ContentType "application/json" `
  -Body '{"date": "2022-01-08", "reserves": {"mode": "reserves", "ratio": null}}'

$r.cost; $r.cost_breakdown; $r.reserves
```

To see an error's `detail` in PowerShell, wrap the call in `try { ... } catch { $_.ErrorDetails.Message }`.

---

## 9. Results

### 9.1 JSON `results`

One table per key, as a list of rows. Only the types that were optimized are present. Units in the
headers come from `POWER_UNIT` (kW below).

| Key | One row per | Main columns |
|---|---|---|
| `Bids` | step | `Hour`; `P_E`, `P_G`, `P_biomass`; `U_E`, `D_E` (`null` with mode `"none"`); `P_total_bidding (€)` and its parts `P_electricity(€)`, `P_reserves(€)`, `P_gas(€)`, `P_biomass(€)`; `P_total_penalty_*` (power flow only) |
| `CEL_Breakdown` | CEL and step | `CEL`, `Hour`; `P_E_cel`, `P_G_cel`, `P_biomass_cel`, `U_E_cel`, `D_E_cel`; `P_bidding_*_cel`. Summed over CELs = `Bids` |
| `EV cluster` | cluster and step | `Resource`, `ResourceCel`, `Hour`, `Electricity Output (kW)`, `Upward Reserve (kW)`, `Downward Reserve (kW)` |
| `PV` | resource and step | `Resource`, `ResourceCel`, `Hour`, `Electricity Output (kW)`, `Upward Reserve (kW)`, `Downward Reserve (kW)` |
| `WindGenerator` | resource and step | `P_WG`, `U_WG`, `D_WG` |
| `Battery` | resource and step | `SOC_sto_E`, `P_sto_E_ch`, `P_sto_E_dis`, `U_sto_E_*`, `D_sto_E_*`, binaries `b_sto_E_*` |
| `CHP` | resource and step | `CHP_G` (gas in), `CHP_E`, `CHP_H` (electricity, heat out), `U_CHP_*`, `D_CHP_*` |
| `Boiler` | resource and step | `Boiler_B` (biomass in), `Boiler_H` (heat out) |
| `HP` | resource and step | `HP Load`, `Electricity Input`, `Heat Output`, `Upward Reserve`, `Downward Reserve` |
| `GeoExchange` | resource and step | `Electricity Input`, `Heat Output`, `Upward Reserve`, `Downward Reserve` |
| `Electrolyzer` | resource and step | `P_EL_E`, hydrogen production and uses, `U_EL_*`, `D_EL_*` |
| `FuelCell` | resource and step | `P_FC_E`, `P_sto_H2_FC`, `U_FC_E`, `D_FC_E`, `U_sto_H2_FC`, `D_sto_H2_FC` |
| `HydrogenStorage` | resource and step | `SOC_sto_H2`, charge/discharge flows, binaries `b_sto_H2_*`, reserves |
| `ConvGen` | resource and step | `Electricity Output`, `Reactive Output (kvar)` |
| `ElectricalLoad`, `ThermalLoad`, `HydrogenLoad` | load and step | the load (`Electrical Load`, `Reactive Load`; `Thermal Load`; `Hydrogen Load`) |

All resource tables also have `Resource` and `Hour`. For exact columns see each resource's
`save_results()` in `project/resources_models/`.

### 9.2 Excel files

Both the Excel run and the API write to `project/data_outputs/`. The name depends on the reserve
mode and network settings (`get_output_names` in `utils/output_selector.py`), and each run
overwrites the file of the same name.

| Configuration | File |
|---|---|
| Reserves, no power flow | `results_with_reserves_no_powerflow.xlsx` |
| Reserves, distribution power flow | `results_reserves_powerflow_distribution.xlsx` |
| No reserves, no power flow | `results_no_reserves_no_powerflow.xlsx` |
| No reserves, distribution power flow | `results_no_reserves_powerflow_distribution.xlsx` |

With a network but `POWERFLOW = 0`, names end in `_dist`, `_trans` or `_dist_trans` (see the
`OUTPUT_*` names in `config.py`). In the API, a request's `reserves.mode` changes the file name;
the ratio does not.

**Sheets:** `Bids_TOTAL`, `CEL_Breakdown`, one sheet per resource type (same names as the JSON
keys), and for power flow runs `Nodes_DSO` / `Nodes_TSO` and `Lines_DSO` / `Lines_TSO`.

**Debugging file.** `get_output_names` also returns a `..._debugging.xlsx` name, and
`save_model_variables_to_excel_debugging` in `project/save_results.py` can write every model
variable, with sheets filtered by name patterns (`"sto_H2"`, `"EL"`, ...). Neither
`project/main.py` nor the API calls it, so no debugging file is written today.

---

## 10. Configuration

All settings are in `project/config.py`. For Docker, rebuild the image after any change.

**Market and EVs**

| Setting | Default | Description |
|---|---|---|
| `SYSTEM_RESERVES_PARTICIPATION` | `0` | `1` = reserves market, `0` = none. Overridable per request |
| `RATIO_UPWARD_DOWNWARD_RESERVE` | `2` | `U = ratio × D` for optimized resources; `None` = no constraint. Overridable per request |
| `EV_DATAFEV_NODE` | `"datafev"` | Node label given to datafev clusters |

**Time, units, solver**

| Setting | Default | Description |
|---|---|---|
| `BIDDING_TIME` | `96` | Steps per day: `24` or `96`. Keep `96` for the API; set `24` for the Excel example |
| `POWER_UNIT` | `"kW"` | `"kW"` or `"MW"`: labels only |
| `SOLVER` | `"highs"` | `"highs"` (default) or `"ipopt"`. HiGHS is the `highspy` package from `requirements.txt`; the Docker image has both. Solver options are set per solver (`solver_options` in `optimization_model.py`): Ipopt gets `tol`, `constr_viol_tol` and `acceptable_tol` 1e-3, `mu_strategy` and, with `ENFORCE_DISCRETE`, warm start; HiGHS gets none and solves with its own defaults (feasibility 1e-7, relative MIP gap 1e-4) |
| `CELL_NAME` | `"resources_example2"` | Excel run input file (not used by the API) |

**Power flow and network**

| Setting | Default | Description |
|---|---|---|
| `POWERFLOW` | `0` | `1` = add power flow constraints. Then the API accepts no resource selection and no `"ev"` |
| `DISTRIBUTION_SYSTEM` | `0` | Include the distribution network |
| `TRANSMISSION_SYSTEM` | `0` | Include the transmission network |
| `BRANCH_LIMIT_TYPE` | `BRANCH_LIMIT_APPARENT_POWER` | `0` \|S\|, `1` mixed P/Q, `2` current magnitude, `3` longitudinal current |
| `SLACKS_GRID_OPERATION_VOLTAGE` | `1` | Penalize voltage violations instead of making the model infeasible |
| `SLACKS_GRID_OPERATION_BRANCH_FLOW` | `1` | Same for branch flow limits |
| `SLACKS_NODE_BALANCE_ACTIVE_POWER` | `1` | Same for active power node balance |
| `SLACKS_NODE_BALANCE_REACTIVE_POWER` | `1` | Same for reactive power node balance |
| `ENFORCE_DISCRETE` | `False` | Enforce integer variables |
| `TRANSF_REG` | `True` | Transformer tap regulation |
| `ENFORCE_VG` | `True` | Enforce generator (PV) bus voltage |
| `CENTRALIZED_POWERFLOW` | `True` | Leave `True`. `False` is a placeholder for a future decentralized formulation, and no other code defines an objective |

Tuning constants (`VMAG_VIOLATION_ALLOWED`, `SIJ_VIOLATION_ALLOWED`, `NODE_BALANCE_SLACK_LIMIT`,
`PENALTY_*`) are documented in `config.py`. `V_SLACK` and `ANGLE_SLACK` are unused.

The rest of `config.py` (required fields per type, sheet names, column mapping, output names)
describes inputs and outputs: change it only together with the code.

---

## 11. Development

### 11.1 Code layout

```
.
├── Dockerfile, .dockerignore, .env.example, requirements.txt, requirements-dev.txt, pytest.ini
├── services/app.py               FastAPI app: endpoints, request models, datafev call, errors
├── utils/
│   ├── db_loader.py              Database queries; EV cluster reindexing
│   ├── inputs_builder.py         build_inputs(target_date): database → one JSON input
│   ├── json_loader.py            API DataLoader: step-count and value validation
│   ├── resource_selection.py     POST /optimize selection
│   └── output_selector.py        Excel result file names
├── project/
│   ├── main.py                   Excel run entry point
│   ├── config.py                 Settings, required fields, sheet names, output paths
│   ├── read_inputs.py            Excel DataLoader
│   ├── initialize_resources.py   Resource objects; class registries
│   ├── initialize_grid.py, initialize_nodes.py, initialize_lines.py
│   ├── save_results.py           Excel and JSON results, CEL costs, EV cost share
│   ├── optimization/
│   │   ├── optimizer.py          run_centralized_optimization
│   │   ├── optimization_model.py Pyomo model, solver options per solver, solve
│   │   ├── bidding.py            Bids, reserves, ratio, objective
│   │   ├── energy_balance.py     Thermal and hydrogen balances
│   │   └── up_/down_powerflow_distribution.py, up_/down_powerflow_transmission.py
│   ├── grid_models/              grid.py, nodes.py, lines.py
│   ├── resources_models/         Resource base class and one file per resource type
│   ├── helper/                   logging, custom exceptions, reserve config validation
│   ├── data_inputs/              Excel input files
│   └── data_outputs/             Result files
└── tests/                        pytest suite (11.2)
```

**How a `POST /optimize` request flows:** validate the body and reserve settings → call datafev
(only with `ev`) → load the day's resources and series (`build_inputs`) → select resources → add
EV clusters → check step counts and validate (`json_loader`) → build the model
(`run_centralized_optimization`) → solve (HiGHS by default) → write Excel and return JSON. Body validation
happens before datafev or the database is called; step counts are checked after loading.

### 11.2 Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

- The API tests (`tests/test_optimize_api.py`) stub the database and datafev but solve with the
  real `SOLVER` (HiGHS by default); they are skipped if it isn't available.
- `tests/test_solve_model.py` and `tests/test_reserve_variables.py` always use Ipopt, and are
  skipped if it isn't installed.
- `tests/test_optimize_api.py` runs only when `POWERFLOW`, `DISTRIBUTION_SYSTEM` and
  `TRANSMISSION_SYSTEM` are `0`.

### 11.3 Adding a new resource

1. **Class:** `project/resources_models/resources_<name>.py`, subclass of `Resource`.
   - Call `super().__init__(resource_id_original, resource_id_model, resource_node, resource_cel,
     system_reserves_participation, resource_reserves_participation, hours, units)`.
   - Set `self.type`, the class-level registries (e.g. `resource_count`, ID list), and
     `reserve_var_names` if it offers reserves.
   - Keep `fixed_input = False` unless its values are given (like `ElectricVehicle`).
2. **Methods:**
   - `get_variables(model)`, `get_constraints(model)`. For reserves use
     `self._participates_in_reserves()` and `self._fix_reserves_to_zero(model)`.
   - `save_results(model)` returning a DataFrame with one row per step (ignore the `writer`
     argument still declared in the base class).
   - The outputs used by bids and balances: `get_electricity_output` (positive = consumption),
     `get_gas_output`, `get_biomass_output`, `get_thermal_output`, `get_upward_reserve_output`,
     `get_downward_reserve_output`. Power flow runs also need
     `get_electricity_output_generator`, `get_electricity_output_load`,
     `get_reactive_output_generator`, `get_reactive_output_load`.
3. **Registration:** a branch in `initialize_resources()` and an entry in `RESOURCE_REGISTRIES`
   (`project/initialize_resources.py`).
4. **Inputs:** the type and its fields in `REQUIRED_FIELDS_BY_TYPE` (and `COLUMN_MAPPING` for
   Excel). Time series: `utils/db_loader.py`, `utils/inputs_builder.py`, `utils/json_loader.py`
   and `project/read_inputs.py`.
5. **Results:** `type_to_sheet` in `build_resource_dataframes` and `save_model_to_excel`, both in
   `project/save_results.py`.

---

## 12. Limitations, future work, authors

### Limitations

- Reserve mode and ratio are system-wide per run; only participation is per resource.
- One profile per time step per resource.
- Markets: electricity, gas and biomass energy, and secondary electricity reserves only. Energy
  vectors: electricity, gas, heat and hydrogen.
- Selecting a `HydrogenStorage` without an `Electrolyzer` and a `FuelCell` on the same node fails
  with 500.
- Inputs are not resampled: every series must have exactly `BIDDING_TIME` steps (Excel run and API).
- API requests run one at a time, and each writes the Excel file named after its settings
  ([9.2](#92-excel-files)): a later request with the same reserve mode and network settings
  overwrites the earlier request's Excel file. The JSON response of each request is not affected.

### Future work

- EV clusters as decision variables: datafev is integrated, but its clusters are fixed inputs (the
  optimizer does not choose their power or reserves).
- Decentralized power flow (ADMM).

### Authors

**António Coelho** (INESC TEC / FEUP): antonio.m.coelho@inesctec.pt  
**André Cunha** (INESC TEC / FEUP): andre.f.marques@inesctec.pt
