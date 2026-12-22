"""
FastAPI service that exposes the optimization model.

- GET  /optimize           -> builds inputs from the database (unchanged behaviour)
- POST /optimize           -> same, restricted to a resource selection in the body; with an "ev"
                              field it also calls datafev and adds one ElectricVehicle per cluster
"""
import logging
import os
import threading
import time, json
from datetime import date as Date, datetime, timedelta, timezone
import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, StringConstraints, field_validator
from pydantic_core import PydanticCustomError
from dotenv import load_dotenv
from dataclasses import dataclass
from typing import Annotated, Literal, Optional, Union
from project.optimization.optimizer import run_centralized_optimization
from utils.db_loader import ev_grid_size, reindex_clusters
from utils.inputs_builder import build_inputs, default_target_date, summarize_inputs
from utils.json_loader import DataLoader, clean_cel
from utils.output_selector import get_output_names
from utils.resource_selection import ResourceSelection, SelectionError, select_resources
from project.helper.exceptions import (DatabaseLoadingError, OptimizationError, PriceValidationError,
                                      ResourceReadingError)

from project.config import (SYSTEM_RESERVES_PARTICIPATION, RATIO_UPWARD_DOWNWARD_RESERVE, SOLVER,
                            BIDDING_TIME,
                            POWERFLOW, DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM,
                            INPUT_FILE, EV_DATAFEV_NODE)

from project.helper.helper import apply_log_level, log_and_print, logger
from project.helper.reserves import validate_reserves_config
from project.save_results import save_model_to_excel, model_results_to_json, clean_number, fixed_input_cost

load_dotenv()
apply_log_level()  # LOG_LEVEL may come from .env

# An invalid reserve ratio in config.py (<= 0, not a number, ...) stops the app at start
validate_reserves_config(RATIO_UPWARD_DOWNWARD_RESERVE)

app = FastAPI()

# Base URL of the datafev service (normally a remote server), read from the DATAFEV_URL environment
# variable (.env or `docker run -e`), e.g. https://datafev.example.org:8000. There is no default:
# datafev is only needed for EV requests, which return 503 while it is unset. A trailing "/" is
# dropped. Inside a container, localhost refers to this app itself, not to the host machine.
def datafev_url_from_env() -> str:
    """DATAFEV_URL without surrounding spaces or a trailing "/"; "" if unset or blank."""
    return os.getenv("DATAFEV_URL", "").strip().rstrip("/")


DATAFEV_URL = datafev_url_from_env()
if not DATAFEV_URL:
    logger.warning("DATAFEV_URL is not set: EV requests (\"ev\" in POST /optimize) will return 503.")

# datafev can take minutes to compute forecasts, but an unreachable server should fail fast
DATAFEV_TIMEOUT = httpx.Timeout(300.0, connect=10.0)

# The optimizer keeps model state in class-level attributes (resource/node/line
# registries) and writes results to fixed file names, so only one optimization may
# run at a time. Endpoints are sync and run in FastAPI's thread pool: a second
# request blocks here until the first finishes instead of failing.
_optimization_lock = threading.Lock()


# All timestamps (database and datafev window) are UTC. The datafev window of a target day is 00:00
# to its last step (23:45 at 15 minutes, 23:00 at 60), the same hours the database series cover.
def planning_start_of(day: Date) -> str:
    return f"{day.isoformat()} 00:00:00"


def planning_end_of(day: Date, step_minutes: int) -> str:
    """The last step of the day: 23:45 at 15 minutes, 23:00 at 60 minutes."""
    return str(datetime.combine(day, datetime.min.time()) + timedelta(days=1, minutes=-step_minutes))


def default_step_minutes() -> int:
    return (24 * 60) // BIDDING_TIME


def get_default_planning_start() -> str:
    return planning_start_of(default_target_date())


def get_default_planning_end(data: dict) -> str:
    return planning_end_of(default_target_date(), data.get("time_step_minutes") or default_step_minutes())


# Default planning horizon: the whole of tomorrow (UTC), ending at the last step of the day.
# time_step_minutes comes first: the default planning_end depends on it.
class ForecastRequest(BaseModel):
    time_step_minutes: int = Field(default_factory=default_step_minutes)
    planning_start: str = Field(default_factory=get_default_planning_start)
    planning_end: str = Field(default_factory=get_default_planning_end)


# A CEL in a request: an integer or a non-blank string
CelId = Union[StrictInt, Annotated[StrictStr, StringConstraints(strip_whitespace=True, min_length=1)]]


class EvRequest(ForecastRequest):
    """The "ev" field of POST /optimize: include EV clusters forecast by datafev."""
    model_config = ConfigDict(extra="forbid")

    # CEL of every cluster (all clusters are assumed to be in one place). 3 and "3" are the same CEL
    # (clean_cel); a CEL without resources in the database is allowed: an EV-only CEL.
    cel_id: CelId


# "reserves": reserves market (band and activation); "none": no reserve market
ReserveMode = Literal["reserves", "none"]


class ReservesRequest(BaseModel):
    """
    The "reserves" field of POST /optimize: overrides the reserve settings of config.py for this
    request. A field that is left out keeps the config value. Which resources take part is not set
    here: that stays each resource's own "Reserves participation".
    """
    model_config = ConfigDict(extra="forbid")

    # Not Optional: "mode": null is rejected (leave the field out for the config value)
    mode: ReserveMode = None
    # Omitted: config value. A number > 0: U = ratio * D. null: no U/D relation. Omitted and null
    # are told apart with model_fields_set (see resolve_reserves).
    ratio: Optional[Annotated[float, Field(gt=0, strict=True, allow_inf_nan=False)]] = None

    @field_validator("mode", mode="before")
    @classmethod
    def _flexibility_removed(cls, value):
        # The flexibility market (band only) was removed: a clear message instead of the generic
        # "Input should be 'reserves' or 'none'"
        if value == "flexibility":
            raise PydanticCustomError(
                "reserve_mode_removed",
                "the flexibility market is no longer supported: use 'reserves' (band and "
                "activation) or 'none' (no reserve market)")
        return value


@dataclass(frozen=True)
class ReserveSettings:
    """The reserve settings a run uses: config.py, overridden by the request's "reserves"."""
    mode: str  # one of ReserveMode
    ratio: Optional[float]  # U = ratio * D; None: no relation (always None for mode "none")

    @property
    def system_reserves(self) -> int:
        return int(self.mode == "reserves")

    def as_response(self) -> dict:
        return {"mode": self.mode, "ratio": self.ratio}


def config_reserve_mode() -> str:
    """The reserve market set in config.py, as a ReserveMode."""
    return "reserves" if SYSTEM_RESERVES_PARTICIPATION else "none"


def resolve_reserves(req: Optional[ReservesRequest]) -> ReserveSettings:
    """
    The request's "reserves" over config.py, field by field. With mode "none" there are no
    reserves, so no ratio: setting one in the request is a 422, and the config ratio is ignored.
    """
    fields = set() if req is None else req.model_fields_set
    mode = req.mode if "mode" in fields else config_reserve_mode()
    if mode == "none":
        if "ratio" in fields:
            raise api_error(422, "reserves.ratio cannot be set when the reserve mode is 'none' "
                                 "(no reserve market): leave ratio out, or choose mode "
                                 "'reserves'")
        return ReserveSettings(mode, None)
    return ReserveSettings(mode, req.ratio if "ratio" in fields else RATIO_UPWARD_DOWNWARD_RESERVE)


class OptimizeRequest(ResourceSelection):
    """Body of POST /optimize: a resource selection, optionally with EV clusters and a target date."""
    ev: Optional[EvRequest] = None
    date: Optional[Date] = None  # UTC day to optimize; default: tomorrow (UTC)
    reserves: Optional[ReservesRequest] = None  # default: the reserve settings of config.py


def _window_date(value: str, field: str) -> Date:
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        raise api_error(422, f"ev.{field} is not a date-time: {value!r}")


def resolve_target_date(request: "OptimizeRequest") -> Date:
    """
    The one UTC day every time series (DB and datafev) is taken from: "date" if given, else the
    day of an explicit ev.planning_start (so existing datafev callers keep their day), else tomorrow.
    An explicit ev window must lie on that day.
    """
    explicit = {} if request.ev is None else {
        f: _window_date(getattr(request.ev, f), f)
        for f in ("planning_start", "planning_end") if f in request.ev.model_fields_set}
    target = request.date or explicit.get("planning_start") or explicit.get("planning_end") or default_target_date()
    for field, day in explicit.items():
        if day != target:
            raise api_error(422, f"ev.{field} is on {day.isoformat()}, but the target date is "
                                 f"{target.isoformat()}: all series must be for the same day")
    return target


# To test the forecast endpoint
# class ForecastRequest(BaseModel):
#     planning_start: str = "2022-01-08 07:00:00"
#     planning_end: str = "2022-01-08 13:00:00"
#     time_step_minutes: int = 15


def call_datafev(req: ForecastRequest) -> dict:
    """Call datafev and wait for its JSON response."""
    if not DATAFEV_URL:
        # A configuration problem of this server, not a bad answer from datafev
        raise api_error(503, "datafev is not configured: set the DATAFEV_URL environment variable "
                             "to the base URL of the datafev service")
    log_and_print(f"Calling datafev at {DATAFEV_URL}/v1/compute_forecasts ...")
    try:
        response = httpx.post(
            f"{DATAFEV_URL}/v1/compute_forecasts",
            json=req.model_dump(include=set(ForecastRequest.model_fields)),  # not cel_id
            timeout=DATAFEV_TIMEOUT,
        )
        response.raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as e:  # InvalidURL (e.g. bad port) is not an HTTPError
        raise api_error(502, f"datafev call failed at {DATAFEV_URL}: {type(e).__name__}: {e}")

    try:
        forecast = response.json()
    except ValueError:
        raise api_error(502, f"datafev at {DATAFEV_URL} returned a non-JSON response "
                             f"(HTTP {response.status_code}): {response.text[:200]!r}")
    if not isinstance(forecast, dict) or not isinstance(forecast.get("cluster_forecasts"), list):
        raise api_error(502, f"datafev at {DATAFEV_URL} returned an unexpected response: "
                             f"missing or invalid 'cluster_forecasts' list")

    if logger.isEnabledFor(logging.DEBUG):  # the dump can be large: only built at DEBUG
        logger.debug("datafev full response: " + json.dumps(forecast, default=str))
    log_and_print(
        f"datafev OK: {len(forecast.get('cluster_forecasts', []))} cluster forecasts, "
        f"{len(forecast.get('charging_schedules', []))} charging schedules"
    )
    return forecast


def parse_utc(value: str) -> datetime:
    """A datafev date-time as a naive UTC datetime (an explicit offset is converted to UTC)."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def ev_window(ev: "EvRequest") -> tuple:
    """(start, end) of the datafev window, the grid the cluster forecasts are put on; 422 if invalid."""
    # Another step can never give BIDDING_TIME steps a day: reject it before datafev is called
    expected_step = default_step_minutes()
    if ev.time_step_minutes != expected_step:
        raise api_error(422, f"ev.time_step_minutes={ev.time_step_minutes} does not match "
                             f"BIDDING_TIME={BIDDING_TIME}: use {expected_step} (the default)")
    try:
        start, end = parse_utc(ev.planning_start), parse_utc(ev.planning_end)
        ev_grid_size(start, end, ev.time_step_minutes)
    except ValueError as e:
        raise api_error(422, f"invalid ev window: {e}")
    return start, end


def parse_ev_data_from_forecast(forecast: dict, ev: "EvRequest"):
    """
    Converts datafev cluster_forecasts into the format of the EV series in json_inputs: three lists of
    dicts keyed by Resource_Id and time step index, on the grid planning_start .. planning_end every
    time_step_minutes. datafev only returns the steps where EVs are connected: the other steps
    are 0.0 kW (see reindex_clusters). The clusters are the ones datafev returns.
    """
    start, end = ev_window(ev)
    rows = [
        (entry["cluster_id"], parse_utc(entry["timestamp"]),
         entry["downward_capability_kW"], entry["upward_capability_kW"], entry["cluster_power_kW"],
         entry.get("connected_evs", 0))
        for entry in forecast["cluster_forecasts"]
    ]
    ev_downward, ev_upward, ev_cluster_power, _ev_connected = reindex_clusters(
        rows, start, end, ev.time_step_minutes)
    return ev_downward, ev_upward, ev_cluster_power


def add_ev_clusters(json_inputs: dict, forecast: dict, ev: "EvRequest") -> list:
    """
    Add one ElectricVehicle resource per datafev cluster to json_inputs, with its cluster power,
    upward and downward capability as profiles. EVs are not in dso_resources_input_data, so the
    rows are created here: node EV_DATAFEV_NODE, CEL from the request, reserves participation on.
    Returns the cluster IDs, in datafev order.
    """
    try:
        ev_downward, ev_upward, ev_cluster_power = parse_ev_data_from_forecast(forecast, ev)
    except (KeyError, TypeError, ValueError) as e:
        raise api_error(502, f"datafev at {DATAFEV_URL} returned malformed cluster_forecasts: "
                             f"{type(e).__name__}: {e}")

    # datafev is the only source of EV data: build_inputs leaves these series empty
    json_inputs["EV Downward Capability"] = ev_downward
    json_inputs["EV Upward Capability"] = ev_upward
    json_inputs["EV Cluster Power"] = ev_cluster_power

    cluster_ids = [entry["Resource_Id"] for entry in ev_cluster_power]
    json_inputs["Energy resources"] = json_inputs["Energy resources"] + [
        {"ResourceType": "ElectricVehicle", "Resource_Id": cluster_id, "Cel": clean_cel(ev.cel_id),
         "ResourceNode": EV_DATAFEV_NODE, "Reserves participation": 1}
        for cluster_id in cluster_ids
    ]
    if not cluster_ids:
        log_and_print("datafev returned no clusters: no EV resources added.")
    return cluster_ids


def run_optimization_pipeline(json_inputs: dict, reserves: ReserveSettings) -> dict:
    """Shared logic: load data, optimize, save, build response (one run at a time)."""
    if not _optimization_lock.acquire(blocking=False):
        log_and_print("Another optimization is running; waiting for it to finish...")
        _optimization_lock.acquire()
    try:
        return _run_optimization_pipeline(json_inputs, reserves)
    except ResourceReadingError as e:
        # The DataLoader message names the resource ("Error initialising resource <id>: ...")
        logger.warning(f"Resource reading error: {e}")
        raise api_error(422, str(e))
    except PriceValidationError as e:
        logger.warning(f"Price validation error: {e}")
        raise api_error(422, str(e))
    except OptimizationError as e:
        raise optimization_http_error(e)
    finally:
        _optimization_lock.release()


def api_error(status_code: int, message: str, **extra) -> HTTPException:
    """
    An HTTPException whose detail is a JSON object: {"message": ..., **extra}.
    All errors raised by this service use it (FastAPI's own request-validation 422s don't).
    """
    return HTTPException(status_code=status_code, detail={"message": message, **extra})


# Terminations meaning the model has no feasible solution: a problem with the input (422).
# Compared by name: Pyomo's legacy TerminationCondition (what SolverFactory returns) has
# infeasible and infeasibleOrUnbounded but no locallyInfeasible (ipopt's "locally infeasible
# point" is reported as infeasible); the newer pyomo.contrib.solver interface has locallyInfeasible.
INFEASIBLE_TERMINATIONS = {"infeasible", "locallyInfeasible", "infeasibleOrUnbounded"}


def optimization_http_error(e: OptimizationError) -> HTTPException:
    """
    Map a failed solve to HTTP: an infeasible model is a problem with the input (422),
    any other failure (iteration limit, solver error, solver not found, ...) is a 500.
    """
    termination = e.termination_condition
    extra = {
        "termination_condition": None if termination is None else str(termination),
        "solver_status": None if e.solver_status is None else str(e.solver_status),
    }
    logger.error(f"Optimization error: {e} {extra}")
    if extra["termination_condition"] in INFEASIBLE_TERMINATIONS:
        return api_error(422, str(e), **extra)
    return api_error(500, str(e), **extra, hint="This can be caused by an infeasible resource selection.")


def log_json_inputs(json_inputs: dict):
    """
    INFO: one line per input table (rows, steps per series), and a warning for every table with a
    series whose length is not BIDDING_TIME. DEBUG: also the full JSON inputs.
    """
    info, warnings = summarize_inputs(json_inputs, BIDDING_TIME)
    for line in info:
        log_and_print(line)
    for line in warnings:
        logger.warning(line)
    if logger.isEnabledFor(logging.DEBUG):  # the dump can be large: only built at DEBUG
        logger.debug("JSON INPUTS: " + json.dumps(json_inputs, default=str))


def _run_optimization_pipeline(json_inputs: dict, reserves: ReserveSettings) -> dict:
    log_json_inputs(json_inputs)
    data_loader = DataLoader(json_inputs, bidding_time=BIDDING_TIME)
    log_and_print("Data loaded successfully.")

    results, cost_value, computation_time, resources, up_powerflow = (
        run_centralized_optimization(
            data_loader=data_loader, bidding_time=BIDDING_TIME,
            system_reserves_participation=reserves.system_reserves,
            solver=SOLVER,
            ratio_upward_downward_reserve=reserves.ratio))

    start_time = time.time()
    log_and_print("Saving results to Excel...")

    OUTPUT_NAME, OUTPUT_NAME_DEBUGGING = get_output_names(
        system_reserves=reserves.system_reserves,
        distribution=DISTRIBUTION_SYSTEM,
        transmission=TRANSMISSION_SYSTEM,
        powerflow=POWERFLOW,
    )

    save_model_to_excel(model=results, resources=resources, up_powerflow=up_powerflow,
                        file_name=OUTPUT_NAME, dso=None, agg=None, prices=data_loader.data_prices,
                        system_reserves=reserves.system_reserves)

    log_and_print(f"Execution time={time.time() - start_time:.2f}")

    resource_results = model_results_to_json(
        model=results, resources=resources, prices=data_loader.data_prices,
        system_reserves=reserves.system_reserves,
    )

    # EV clusters are fixed inputs: their cost is a constant inside the model's cost
    ev_cost = fixed_input_cost(results, resources, data_loader.data_prices, BIDDING_TIME,
                               reserves.system_reserves)

    return {
        "cost": clean_number(cost_value),
        # portfolio: the optimized resources; ev: the EV clusters (0 without them). portfolio + ev
        # = cost, up to the rounding of each value to RESULT_DECIMALS
        "cost_breakdown": {"portfolio": clean_number(float(cost_value) - ev_cost),
                           "ev": clean_number(float(ev_cost))},
        "run_time": clean_number(computation_time),
        "reserves": reserves.as_response(),  # the settings used: config.py or the request
        "results": resource_results,
    }


def build_inputs_or_503(target_date: Date) -> dict:
    """build_inputs(target_date), with a database failure on required data reported as HTTP 503."""
    try:
        return build_inputs(target_date)
    except DatabaseLoadingError as e:
        logger.error(f"Database error: {e}")
        raise api_error(503, str(e))


@app.get("/optimize")
def optimize():
    reserves = resolve_reserves(None)  # GET has no body: the config.py reserve settings, no EVs
    initial_logging(reserves, ev=None)
    json_inputs = build_inputs_or_503(default_target_date())
    return run_optimization_pipeline(json_inputs, reserves)


@app.post("/optimize")
def optimize_selected(request: Optional[OptimizeRequest] = None):
    """
    Optimize a subset of dso_resources_input_data:
    selected = resource_ids ∪ (resources matching resource_types AND cel_ids).
    An empty or missing body selects all resources.
    With "ev", datafev is called and one ElectricVehicle per cluster is added to the selection.
    With "reserves", its mode and ratio replace the config.py reserve settings for this request.
    EVs only come from datafev: without "ev" the run has no EVs.
    """
    if request is None:
        request = OptimizeRequest()
    reserves = resolve_reserves(request.reserves)  # 422 before datafev and the database
    if POWERFLOW and not request.is_empty():
        raise api_error(422, "resource selection is not supported with POWERFLOW=1")
    if request.ev is not None and POWERFLOW:  # before datafev is called
        raise api_error(422, "EV clusters are not supported with POWERFLOW=1")
    target_date = resolve_target_date(request)
    if request.ev is not None:
        # The datafev window covers the target day unless the caller gave it explicitly
        defaults = {"planning_start": planning_start_of(target_date),
                    "planning_end": planning_end_of(target_date, request.ev.time_step_minutes)}
        request.ev = request.ev.model_copy(update={
            f: value for f, value in defaults.items() if f not in request.ev.model_fields_set})
        ev_window(request.ev)  # 422 before calling datafev
    initial_logging(reserves, request.ev)
    log_and_print(f"Target date (UTC): {target_date.isoformat()}")

    # datafev first, as before: if it is down, the database is not queried
    forecast = call_datafev(request.ev) if request.ev is not None else None

    json_inputs = build_inputs_or_503(target_date)
    selection_log = request.model_dump(exclude_none=True, exclude={"ev", "date", "reserves"})
    try:
        selected = select_resources(json_inputs["Energy resources"], request)
    except SelectionError as e:
        logger.warning(f"Invalid resource selection {selection_log}: {e}")
        raise api_error(422, str(e))

    selected_ids = [str(row["Resource_Id"]) for row in selected]
    log_and_print(f"Resource selection: {selection_log or 'all resources'} "
                  f"-> {len(selected_ids)} resources: {selected_ids}")
    json_inputs["Energy resources"] = selected

    if forecast is not None:
        ev_cluster_ids = [str(c) for c in add_ev_clusters(json_inputs, forecast, request.ev)]
        log_and_print(f"EV clusters (CEL {request.ev.cel_id}, node {EV_DATAFEV_NODE!r}): {ev_cluster_ids}")

    # The response is cost, run_time, reserves and results; the selection and the EV clusters are logged
    return run_optimization_pipeline(json_inputs, reserves)


def initial_logging(reserves: ReserveSettings, ev: Optional["EvRequest"]):
    """Log the run configuration, with the reserve settings this run uses and its "ev" (if any)."""
    reserves_label = {"reserves": "Reserves participation", "none": "No reserves participation"}[reserves.mode]
    if reserves.mode != "none":
        reserves_label += (" (no upward/downward ratio)" if reserves.ratio is None
                           else f" (upward = {reserves.ratio} x downward)")

    system_type = (
        "DISTRIBUTION" if (DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM)
        else "TRANSMISSION" if (TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM)
        else "DISTRIBUTION AND TRANSMISSION" if (TRANSMISSION_SYSTEM and DISTRIBUTION_SYSTEM)
        else "No system considered"
    )

    log_and_print("========== Run Configuration ==========")
    log_and_print(f"Solver: {SOLVER}")
    log_and_print(f"Bidding time: {BIDDING_TIME} time steps per day")
    log_and_print(f"Reserves participation: {reserves_label}")
    log_and_print(f"Powerflow considered: {'Yes' if POWERFLOW else 'No'}")
    log_and_print(f"Distribution or Transmission system: {system_type}")
    ev_label = "No" if ev is None else f"Yes (datafev, CEL {ev.cel_id})"
    log_and_print(f"EV participation: {ev_label}")
    log_and_print(f"Input file: {INPUT_FILE}")
    log_and_print("=======================================")
