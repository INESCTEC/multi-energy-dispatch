"""
Builds the full input dictionary for the optimization model by fetching all
required data from the database and organizing it into the expected JSON structure.

The function:
- Retrieves nodes, lines, grid, energy resources, load, generation, and price data.
- Returns a structured dictionary ready to be used as model input.
"""
from datetime import date, datetime, timedelta, timezone
from functools import partial

from project.helper.exceptions import DatabaseConnectionError, DatabaseLoadingError
from project.helper.helper import log_and_print, logger
from utils.db_loader import (
    fetch_dso_powerflow_input_data,
    fetch_dso_powerflow_nodes_input_data,
    fetch_dso_powerflow_lines_input_data,
    fetch_dso_resources_input_data,
    fetch_electrical_load_data,
    fetch_hp_load_data,
    fetch_pv_data,
    fetch_wind_data,
    fetch_biomass_data,
    fetch_biogas_data,
    fetch_day_ahead_market_prices,
    fetch_geothermal_data,
    fetch_hydrogen_data, fetch_tso_powerflow_input_data, fetch_tso_powerflow_nodes_input_data,
    fetch_tso_powerflow_lines_input_data, fetch_dso_tso_boundary_input_data,
)


# Keys of json_inputs that are metadata, not data tables
TARGET_DATE_KEY = "Target date"   # ISO date (UTC) the dated series were fetched for
LOAD_ERRORS_KEY = "Load errors"   # {series key: "ExceptionType: message"} for loads that failed


def default_target_date() -> date:
    """Tomorrow in UTC (all DB timestamps are UTC), the same day as the default datafev window."""
    return datetime.now(timezone.utc).date() + timedelta(days=1)


def _record_load_error(json_inputs, key, e):
    """Keep a failed load's exception, so a later "no data" error can report the real cause."""
    json_inputs[LOAD_ERRORS_KEY][key] = f"{type(e).__name__}: {e}"


def _safe_extend(json_inputs, key, fetch_fn):
    try:
        data = fetch_fn()
        json_inputs[key].extend(data)
        log_and_print(f"{key} data from DB successfully merged.")
    except DatabaseConnectionError:
        raise  # no connection at all: every other load would wait for the same timeout
    except Exception as e:
        logger.warning(f"Failed to load {key} — {e}")
        _record_load_error(json_inputs, key, e)


def _required_extend(json_inputs, key, fetch_fn):
    """
    Like _safe_extend, but raises: without this data the optimization must not run.
    (A swallowed "Energy resources" failure would run an empty model, or make every
    requested resource look unknown to the resource selection.)
    """
    try:
        data = fetch_fn()
    except DatabaseConnectionError:
        raise  # already a DatabaseLoadingError ("Cannot connect to the database: ...")
    except Exception as e:
        raise DatabaseLoadingError(f"Failed to load {key} from the database: {e}") from e
    json_inputs[key].extend(data)
    log_and_print(f"{key} data from DB successfully merged.")


def _drop_database_ev_rows(json_inputs):
    """
    EVs only come from datafev (a request with "ev"): ElectricVehicle rows in the resources
    table are ignored, with a warning naming them.
    """
    rows = json_inputs["Energy resources"]
    ev_ids = [str(r.get("Resource_Id")) for r in rows if r.get("ResourceType") == "ElectricVehicle"]
    if ev_ids:
        logger.warning(f"ElectricVehicle rows in the resources table are ignored (EVs only come from "
                       f"datafev, via \"ev\" in the request): {ev_ids}")
        json_inputs["Energy resources"] = [r for r in rows if r.get("ResourceType") != "ElectricVehicle"]


def build_inputs(target_date: date | None = None):
    """
    Fetch all inputs. Every dated time series (PV, wind, geothermal, hydrogen, biomass, biogas,
    prices) is fetched for the same UTC day `target_date` (default: tomorrow, UTC).
    Optional loads that fail are skipped with a warning, but a failed connection
    (DatabaseConnectionError) stops at once: one connect timeout, not one per table.
    No EV data is read from the database: the EV series stay empty unless the API adds datafev
    clusters (add_ev_clusters), and ElectricVehicle rows of the resources table are ignored.
    """
    if target_date is None:
        target_date = default_target_date()
    json_inputs = {
        TARGET_DATE_KEY: target_date.isoformat(),
        LOAD_ERRORS_KEY: {},
        "GRID DSO": [],
        "GRID TSO": [],
        "Nodes DSO": [],
        "Nodes TSO": [],
        "Lines DSO": [],
        "Lines TSO": [],
        "Line Connect": [],
        "Energy resources": [],
        "Electrical loads": [],
        "Hydrogen loads": [],
        "HP loads": [],
        "PV generation": [],
        "Wind generation": [],
        "Boiler": [],
        "CHP": [],
        "GeoExchange": [],
        "EV Downward Capability": [],
        "EV Upward Capability": [],
        "EV Cluster Power": [],
        "Prices": [],
    }

    _safe_extend(json_inputs, "GRID DSO",         fetch_dso_powerflow_input_data)
    _safe_extend(json_inputs, "GRID TSO",         fetch_tso_powerflow_input_data)

    _safe_extend(json_inputs, "Nodes DSO",        fetch_dso_powerflow_nodes_input_data)
    _safe_extend(json_inputs, "Nodes TSO",        fetch_tso_powerflow_nodes_input_data)

    _safe_extend(json_inputs, "Lines DSO",        fetch_dso_powerflow_lines_input_data)
    _safe_extend(json_inputs, "Lines TSO",        fetch_tso_powerflow_lines_input_data)
    _safe_extend(json_inputs, "Line Connect",     fetch_dso_tso_boundary_input_data)

    _required_extend(json_inputs, "Energy resources", fetch_dso_resources_input_data)
    _drop_database_ev_rows(json_inputs)
    _safe_extend(json_inputs, "Electrical loads", fetch_electrical_load_data)
    _safe_extend(json_inputs, "Hydrogen loads",   partial(fetch_hydrogen_data, target_date))
    _safe_extend(json_inputs, "HP loads",         fetch_hp_load_data)
    _safe_extend(json_inputs, "PV generation",    partial(fetch_pv_data, target_date))
    _safe_extend(json_inputs, "Wind generation",  partial(fetch_wind_data, target_date))
    _safe_extend(json_inputs, "Boiler",           partial(fetch_biomass_data, target_date))
    _safe_extend(json_inputs, "CHP",              partial(fetch_biogas_data, target_date))
    _safe_extend(json_inputs, "GeoExchange",      partial(fetch_geothermal_data, target_date))
    _safe_extend(json_inputs, "Prices",           partial(fetch_day_ahead_market_prices, target_date))

    return json_inputs


def _series_length(entry: dict) -> int:
    """Number of time steps of one series entry: its positional keys "0", "1", ... ."""
    return sum(1 for k in entry if str(k).isdigit())


def summarize_inputs(json_inputs: dict, bidding_time: int) -> tuple[list[str], list[str]]:
    """
    A compact description of json_inputs for the log, instead of the full dump: one line per
    input table with its number of rows and, for time-series tables, the number of steps per
    series. Returns (info lines, warning lines); a warning names every series whose length is not
    bidding_time (only series of optimized resources are rejected later, with a 422).
    """
    info, warnings = [f"Inputs (BIDDING_TIME={bidding_time}):"], []
    for key, table in json_inputs.items():
        if key in (TARGET_DATE_KEY, LOAD_ERRORS_KEY) or not isinstance(table, list):
            continue
        lengths = {}  # steps -> ids of the series with that many steps
        for entry in table:
            if isinstance(entry, dict) and (n := _series_length(entry)):
                lengths.setdefault(n, []).append(entry.get("Resource_Id", entry.get("Price", "?")))
            elif isinstance(entry, dict) and "Price" in entry:
                lengths.setdefault(0, []).append(entry["Price"])  # a price label without values
        if not lengths:
            info.append(f"  {key}: {len(table)} rows")
            continue
        steps = ", ".join(f"{n} steps ({len(ids)})" for n, ids in sorted(lengths.items()))
        info.append(f"  {key}: {len(table)} series, {steps}")
        bad = [str(i) for n, ids in sorted(lengths.items()) if n != bidding_time for i in ids]
        if bad:
            warnings.append(f"{key}: {len(bad)} series with a length != BIDDING_TIME="
                            f"{bidding_time}: {bad}")
    return info, warnings
