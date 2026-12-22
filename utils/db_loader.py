import psycopg2
from psycopg2 import sql
from dotenv import load_dotenv
import os
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from project.helper.exceptions import DatabaseConnectionError
# The app logger: EV grid warnings go to the console and logs.log and follow LOG_LEVEL
from project.helper.helper import logger

# Seconds to wait for the database server to accept the connection. Without it an unreachable
# HOST (e.g. a remote server behind a firewall) blocks for the OS TCP timeout, often minutes.
DB_CONNECT_TIMEOUT = 10


def get_connection():
    """
    Open a database connection from the HOST, DATABASE, USER and PASSWORD environment variables
    (.env or `docker run -e`). The only place that connects: rename env vars here if needed.

    Raises DatabaseConnectionError if the connection cannot be opened, so callers can tell it
    apart from a failed query (psycopg2 raises OperationalError for both).
    """
    try:
        return psycopg2.connect(
            host=os.getenv("HOST"),
            database=os.getenv("DATABASE"),
            user=os.getenv("USER"),
            password=os.getenv("PASSWORD"),
            connect_timeout=DB_CONNECT_TIMEOUT,
        )
    except psycopg2.OperationalError as e:
        raise DatabaseConnectionError(f"Cannot connect to the database: {e}".strip()) from e


def fetch_dso_powerflow_input_data():
    """
       Reads grid table and returns one array: grid
       """

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT s_base, is_transmission FROM dso_powerflow_input_data;")
    rows = cur.fetchall()

    grid = []

    for row in rows:
        s_base, is_transmission = row

        # Energy resources
        grid_obj = {
            "S_base(MVA)": s_base,
            "is_transmission": is_transmission,
        }
        grid.append(grid_obj)

    cur.close()
    conn.close()
    return grid


def fetch_tso_powerflow_input_data():
    """
       Reads grid table and returns one array: grid
       """

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT s_base, is_transmission FROM tso_powerflow_input_data;")
    rows = cur.fetchall()

    grid = []

    for row in rows:
        s_base, is_transmission = row

        # Energy resources
        grid_obj = {
            "S_base(MVA)": s_base,
            "is_transmission": is_transmission,
        }
        grid.append(grid_obj)

    cur.close()
    conn.close()
    return grid


def fetch_dso_powerflow_nodes_input_data():
    conn = get_connection()

    try:
        with conn.cursor() as cur:
            # Fetch base node data
            cur.execute("""
                SELECT node_id, node_type, v_base, v_setpoint, slack, gs, bs, v_min, v_max
                FROM dso_powerflow_nodes_input_data
                ORDER BY node_id;
            """)
            node_rows = cur.fetchall()

            # Fetch profiles aggregated per node, ordered by timestamp
            cur.execute("""
                SELECT node_id,
                       array_agg(p_gen  ORDER BY ts) AS p_gen,
                       array_agg(q_gen  ORDER BY ts) AS q_gen,
                       array_agg(p_load ORDER BY ts) AS p_load,
                       array_agg(q_load ORDER BY ts) AS q_load
                FROM dso_powerflow_node_profiles
                GROUP BY node_id;
            """)
            profile_rows = cur.fetchall()
    finally:
        conn.close()

    # Build lookup: {node_id: {p_gen: [], q_gen: [], p_load: [], q_load: []}}
    profiles = {}
    for node_id, p_gen, q_gen, p_load, q_load in profile_rows:
        profiles[str(node_id)] = {
            "p_gen": p_gen or [],
            "q_gen": q_gen or [],
            "p_load": p_load or [],
            "q_load": q_load or [],
        }

    nodes = []
    for row in node_rows:
        node_id, node_type, v_base, slack, v_setpoint, gs, bs, v_min, v_max = row
        node_profiles = profiles.get(str(node_id), {})

        nodes_obj = {
            "Node_id": node_id,
            "Node_type": node_type,
            "V_base(kV)": v_base,
            "Slack": slack,
            "Gs": gs,
            "Bs": bs,
            "V_min(pu)": v_min,
            "V_max(pu)": v_max,
            "p_gen": node_profiles.get("p_gen", []),
            "q_gen": node_profiles.get("q_gen", []),
            "p_load": node_profiles.get("p_load", []),
            "q_load": node_profiles.get("q_load", []),
        }
        nodes.append(nodes_obj)

    return nodes


def fetch_tso_powerflow_nodes_input_data():
    conn = get_connection()

    try:
        with conn.cursor() as cur:
            # Fetch base node data
            cur.execute("""
                SELECT node_id, node_type, v_base, v_setpoint, slack, gs, bs, v_min, v_max
                FROM tso_powerflow_nodes_input_data
                ORDER BY node_id;
            """)
            node_rows = cur.fetchall()

            # Fetch profiles aggregated per node, ordered by timestamp
            cur.execute("""
                SELECT node_id,
                       array_agg(p_gen  ORDER BY ts) AS p_gen,
                       array_agg(q_gen  ORDER BY ts) AS q_gen,
                       array_agg(p_load ORDER BY ts) AS p_load,
                       array_agg(q_load ORDER BY ts) AS q_load
                FROM tso_powerflow_node_profiles
                GROUP BY node_id;
            """)
            profile_rows = cur.fetchall()
    finally:
        conn.close()

    # Build lookup: {node_id: {p_gen: [], q_gen: [], p_load: [], q_load: []}}
    profiles = {}
    for node_id, p_gen, q_gen, p_load, q_load in profile_rows:
        profiles[str(node_id)] = {
            "p_gen": p_gen or [],
            "q_gen": q_gen or [],
            "p_load": p_load or [],
            "q_load": q_load or [],
        }

    nodes = []
    for row in node_rows:
        node_id, node_type, v_base, slack, v_setpoint, gs, bs, v_min, v_max = row
        node_profiles = profiles.get(str(node_id), {})

        nodes_obj = {
            "Node_id": node_id,
            "Node_type": node_type,
            "V_base(kV)": v_base,
            "Slack": slack,
            "Gs": gs,
            "Bs": bs,
            "V_min(pu)": v_min,
            "V_max(pu)": v_max,
            "p_gen": node_profiles.get("p_gen", []),
            "q_gen": node_profiles.get("q_gen", []),
            "p_load": node_profiles.get("p_load", []),
            "q_load": node_profiles.get("q_load", []),
        }
        nodes.append(nodes_obj)

    return nodes


def fetch_dso_powerflow_lines_input_data():
    """
    Reads lines_data table and returns one array: lines_data
    """

    conn = get_connection()
    cur = conn.cursor()
    cur.execute(
        "SELECT line_id, from_node, to_node, r, x, b_charging, s_max, transformer, "
        "ratio, r_min, r_max, n_tap_pos, vmag_reg FROM dso_powerflow_lines_input_data;"
    )
    rows = cur.fetchall()

    lines = []

    for row in rows:
        line_id, from_node, to_node, r, x, b_charging, s_max, transformer, ratio, r_min, r_max, n_tap_pos, vmag_reg = row

        lines_obj = {
            "Line_id": line_id,
            "From": from_node,
            "To": to_node,
            "R_(pu)": r,
            "X_(pu)": x,
            "B_charging_(pu)": b_charging,
            "S_max(MVA)": s_max,
            "Transformer": transformer,
            "Ratio": ratio,
            "R_min": r_min,
            "R_max": r_max,
            "N_tap_pos": n_tap_pos,
            "vmag_reg": vmag_reg,
        }
        lines.append(lines_obj)

    cur.close()
    conn.close()
    return lines


def fetch_tso_powerflow_lines_input_data():
    """
       Reads lines_data table and returns one array: lines_data
       """

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT line_id, from_node, to_node, r, x, b_charging, s_max, transformer, ratio, r_min, r_max, "
                "n_tap_pos, vmag_reg FROM tso_powerflow_lines_input_data;")
    rows = cur.fetchall()

    lines = []

    for row in rows:
        line_id, from_node, to_node, r, x, b_charging, s_max, transformer, ratio, r_min, r_max, n_tap_pos, vmag_reg = row

        # Energy resources
        lines_obj = {
            "Line_id": line_id,
            "From": from_node,
            "To": to_node,
            "R_(pu)": r,
            "X_(pu)": x,
            "B_charging_(pu)": b_charging,
            "S_max(MVA)": s_max,
            "Transformer": transformer,
            "Ratio": ratio,
            "R_min": r_min,
            "R_max": r_max,
            "N_tap_pos": n_tap_pos,
            "vmag_reg": vmag_reg
        }
        lines.append(lines_obj)

    cur.close()
    conn.close()
    return lines


def fetch_dso_tso_boundary_input_data():
    """
       Reads lines_data table and returns one array: lines_data
       """

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT line_id, from_node, to_node, r, x, b_charging, s_max, transformer, ratio, r_min, r_max, "
                "n_tap_pos, vmag_reg FROM dso_tso_boundary_lines;")
    rows = cur.fetchall()

    lines = []

    for row in rows:
        line_id, from_node, to_node, r, x, b_charging, s_max, transformer, ratio, r_min, r_max, n_tap_pos, vmag_reg = row

        # Energy resources
        lines_obj = {
            "Line_id": line_id,
            "From": from_node,
            "To": to_node,
            "R_(pu)": r,
            "X_(pu)": x,
            "B_charging_(pu)": b_charging,
            "S_max(MVA)": s_max,
            "Transformer": transformer,
            "Ratio": ratio,
            "R_min": r_min,
            "R_max": r_max,
            "N_tap_pos": n_tap_pos,
            "vmag_reg": vmag_reg
        }
        lines.append(lines_obj)

    cur.close()
    conn.close()
    return lines


def fetch_dso_resources_input_data():
    """
    Reads dso_resources_input_data table and returns one array: energy_resources
    """
    conn = get_connection()

    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT resourcetype, resourceid, cel_id, resourcenode,
                       reserves_participation, maximum_capacity, minimum_capacity, initial_soc,
                       maximum_power, maximum_charging_power, maximum_discharging_power,
                       cop, efficiency, efficiency_heat, efficiency_electricity,
                       efficiency_charging, efficiency_discharging, losses,
                       flexibility_range, p_max, p_min, q_max, q_min
                FROM dso_resources_input_data;
            """)
            rows = cur.fetchall()
    finally:
        conn.close()

    energy_resources = []

    for row in rows:
        (resource_type, resource_id, cel_id, resource_node,
         reserves_participation, maximum_capacity, minimum_capacity, initial_soc,
         maximum_power, maximum_charging_power, maximum_discharging_power,
         cop, efficiency, efficiency_heat, efficiency_electricity,
         efficiency_charging, efficiency_discharging, losses,
         flexibility_range, p_max, p_min, q_max, q_min) = row

        energy_obj = {
            "ResourceType": resource_type,
            "Resource_Id": resource_id,
            "Cel": cel_id,
            "ResourceNode": resource_node,
            "Reserves participation": reserves_participation,
            "Maximum capacity": float(maximum_capacity) if maximum_capacity is not None else None,
            "Minimum capacity": float(minimum_capacity) if minimum_capacity is not None else None,
            "Initial SOC": float(initial_soc) if initial_soc is not None else None,
            "Maximum power": float(maximum_power) if maximum_power is not None else None,
            "Maximum charging power": float(maximum_charging_power) if maximum_charging_power is not None else None,
            "Maximum discharging power": float(
                maximum_discharging_power) if maximum_discharging_power is not None else None,
            "COP": float(cop) if cop is not None else None,
            "Efficiency": float(efficiency) if efficiency is not None else None,
            "Efficiency heat": float(efficiency_heat) if efficiency_heat is not None else None,
            "Efficiency electricity": float(efficiency_electricity) if efficiency_electricity is not None else None,
            "Efficiency charging": float(efficiency_charging) if efficiency_charging is not None else None,
            "Efficiency discharging": float(efficiency_discharging) if efficiency_discharging is not None else None,
            "Losses": float(losses) if losses is not None else None,
            "Flexibility range": float(flexibility_range) if flexibility_range is not None else None,
            "Pmax": float(p_max) if p_max is not None else None,
            "Pmin": float(p_min) if p_min is not None else None,
            "Qmax": float(q_max) if q_max is not None else None,
            "Qmin": float(q_min) if q_min is not None else None,
        }
        energy_resources.append(energy_obj)

    return energy_resources


def fetch_electrical_load_data():
    """
       Reads electrical_load table and returns two arrays: energy_resources e electrical_load
       """

    conn = get_connection()
    cur = conn.cursor()
    cur.execute("SELECT resourcenumber, d_forecast FROM electrical_load_data;")
    rows = cur.fetchall()

    electrical_load = []

    for row in rows:
        resourcenumber, d_forecast = row

        # electrical_load
        generation_entry = {"Resource_Id": resourcenumber}
        for hour, value in enumerate(d_forecast):
            generation_entry[str(hour)] = value
        electrical_load.append(generation_entry)

    cur.close()
    conn.close()
    return electrical_load


# ---------------------------------------------------------------------------
# Time-series inputs
#
# The dated time-series fetchers below return only the rows of ONE TARGET DAY (`day`),
# the same day for every table: all timestamps are UTC (timestamp without time zone holding
# UTC), so the day is [day 00:00, day+1 00:00) UTC. Rows are keyed by position: "0", "1", ...
# The series are returned as stored, with as many steps as rows on the day. They do not know
# BIDDING_TIME: json_loader checks that each series has exactly BIDDING_TIME steps (422 if not).
# A resource with no rows on `day` is simply absent; json_loader reports it (422).
# ---------------------------------------------------------------------------

def _run_query(query, params=None):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchall()
    finally:
        conn.close()


def _day_bounds(day: date):
    """[day 00:00, day+1 00:00) as naive datetimes, to compare with UTC timestamp columns."""
    start = datetime.combine(day, time.min)
    return start, start + timedelta(days=1)


def _fetch_day(table, id_col, value_cols, day: date):
    """
    Rows (id, timestamp, *values) of the UTC day `day`, ordered by id and timestamp.
    A half-open timestamp range (not "timestamp"::date) so an index on "timestamp" is used.
    """
    query = sql.SQL("""
        SELECT t.{id_col}, t."timestamp", {values}
        FROM {table} t
        WHERE t."timestamp" >= %s AND t."timestamp" < %s
        ORDER BY t.{id_col}, t."timestamp";
    """).format(
        table=sql.Identifier(table),
        id_col=sql.Identifier(id_col),
        values=sql.SQL(", ").join(
            sql.SQL("t.") + sql.Identifier(c) for c in value_cols
        ),
    )
    return _run_query(query, _day_bounds(day))


def _build_profiles(rows, n_series=1):
    """
    rows: (resource_id, timestamp, v1, ..., vn), ordered by id then time.
    Returns n_series lists of {"Resource_Id": id, "0": v, "1": v, ...}.
    """
    series = [defaultdict(dict) for _ in range(n_series)]
    for resource_id, _timestamp, *values in rows:
        for profiles, value in zip(series, values):
            entry = profiles[resource_id]
            if not entry:
                entry["Resource_Id"] = resource_id
            entry[str(len(entry) - 1)] = value  # next index: 0, 1, 2, ...
    return [list(p.values()) for p in series]


def _single_profile(table, id_col, day: date):
    rows = _fetch_day(table, id_col, ["value"], day)
    return _build_profiles(rows)[0]


# ---------------------------------------------------------------------------
# Generation / load profiles
# ---------------------------------------------------------------------------

def fetch_pv_data(day: date):
    """PV forecast from plant_forecast, UTC day `day`, per plant."""
    return _single_profile("plant_forecast", "plant_id", day)


def fetch_wind_data(day: date):
    """Wind forecast from plant_forecast, UTC day `day`, per plant."""
    return _single_profile("plant_forecast", "plant_id", day)


def fetch_geothermal_data(day: date):
    """Geothermal profiles from geothermal_data, UTC day `day`, per device."""
    return _single_profile("geothermal_data", "device_id", day)


def fetch_hydrogen_data(day: date):
    """Hydrogen load from hydrogen_data, UTC day `day`, per device."""
    return _single_profile("hydrogen_data", "device_id", day)


def fetch_biomass_data(day: date):
    """Biomass profiles from biomass_data, UTC day `day`, per device."""
    return _single_profile("biomass_data", "device_id", day)


def fetch_biogas_data(day: date):
    """Biogas profiles from biogas_data, UTC day `day`, per device."""
    return _single_profile("biogas_data", "device_id", day)


def fetch_hp_load_data():
    """
    Heat-pump load from hp_load_data (one d_forecast array per resource).
    This table has no timestamp, so there is no "most recent day" to pick;
    if a resource has several rows, the last one returned wins.
    """
    rows = _run_query("SELECT resourcenumber, d_forecast FROM hp_load_data;")

    hp_load = {}
    for resourcenumber, d_forecast in rows:
        entry = {"Resource_Id": resourcenumber}
        for step, value in enumerate(d_forecast or []):
            entry[str(step)] = value
        hp_load[resourcenumber] = entry

    return list(hp_load.values())


# ---------------------------------------------------------------------------
# EV clusters
#
# datafev only writes rows for the time steps where EVs are connected (e.g. 07:00-12:00), but
# the optimisation runs over the whole planning grid. reindex_clusters puts every row in its
# time slot and fills the slots without a row with real zeros: there the cluster's fixed power and
# reserves are 0 (EV clusters are fixed inputs of the model, see resources_evcluster.py).
# Used for datafev's HTTP response (services/app.py): EVs only come from datafev.
# ---------------------------------------------------------------------------

# Values of an EV slot with no row: no EVs connected, no power, no upward/downward capability
EV_SERIES = ("downward_capability_kW", "upward_capability_kW", "cluster_power_kW", "connected_evs")
EV_FILL = (0.0, 0.0, 0.0, 0)


def ev_grid_size(start: datetime, end: datetime, step_minutes: int) -> int:
    """
    Number of steps of the grid start, start + step, ..., end (both ends included).
    ValueError if the step is not positive or end is not on the grid at or after start.
    """
    step = timedelta(minutes=step_minutes)
    if step_minutes <= 0:
        raise ValueError(f"time_step_minutes must be positive, got {step_minutes}")
    if end < start or (end - start) % step:
        raise ValueError(f"planning_end {end} is not on the {step_minutes}-minute grid "
                         f"starting at planning_start {start}")
    return (end - start) // step + 1


def reindex_clusters(rows, start: datetime, end: datetime, step_minutes: int, cluster_ids=()):
    """
    rows: (cluster_id, timestamp, downward, upward, cluster_power, connected_evs), naive UTC timestamps.
    Returns ev_downward, ev_upward, ev_cluster_power, ev_connected: per cluster
    {"Resource_Id": id, "0": v, ..., str(n - 1): v} on the grid start, start + step, ..., end.

    - A slot without a row gets EV_FILL (0.0 kW, 0 EVs), so does a NULL value.
    - Every id in cluster_ids is included, with all slots zero if it has no rows; clusters with
      rows come after them, in row order.
    - Warns (does not fail) on a missing slot between a cluster's first and last row (a gap in
      datafev's output, not "no EVs"), on rows outside the grid or between its steps (dropped),
      on duplicate timestamps (last row wins) and on NULL values.
    """
    n = ev_grid_size(start, end, step_minutes)
    step = timedelta(minutes=step_minutes)
    slots = {cluster_id: {} for cluster_id in cluster_ids}  # cluster -> {slot: values}

    for cluster_id, timestamp, *values in rows:
        index, remainder = divmod(timestamp - start, step)
        if remainder or not 0 <= index < n:
            logger.warning("EV cluster %s: row at %s is not on the %s-minute grid %s .. %s: dropped",
                           cluster_id, timestamp, step_minutes, start, end)
            continue
        cluster = slots.setdefault(cluster_id, {})
        if index in cluster:
            logger.warning("EV cluster %s: several rows at %s: the last one is used", cluster_id, timestamp)
        if any(v is None for v in values):
            logger.warning("EV cluster %s: NULL value at %s (%s): 0 used",
                           cluster_id, timestamp, dict(zip(EV_SERIES, values)))
        cluster[index] = [fill if v is None else v for v, fill in zip(values, EV_FILL)]

    for cluster_id, cluster in slots.items():
        if cluster:
            gaps = [i for i in range(min(cluster), max(cluster) + 1) if i not in cluster]
            if gaps:
                logger.warning("EV cluster %s: %d missing time step(s) between its first and last row "
                               "(gap in datafev's output, filled with 0): %s", cluster_id, len(gaps),
                               ", ".join(str(start + i * step) for i in gaps))

    output = tuple([] for _ in EV_FILL)
    for cluster_id, cluster in slots.items():
        for k, (profiles, fill) in enumerate(zip(output, EV_FILL)):
            entry = {"Resource_Id": cluster_id}
            for i in range(n):
                entry[str(i)] = cluster[i][k] if i in cluster else fill
            profiles.append(entry)
    return output


# ---------------------------------------------------------------------------
# Prices
# ---------------------------------------------------------------------------

PRICE_TYPES = [
    "Energy",
    "Secondary band up",
    "Secondary band down",
    "Upward activation",
    "Downward activation",
    "Gas",
    "Biomass",
    "Ratio up",
    "Ratio down",
]


def fetch_day_ahead_market_prices(day: date):
    """
    Day-ahead prices for the UTC day `day` in day_ahead_market_prices.
    Returns one dict per price type, keyed by position ("0", "1", ...);
    with no rows on `day`, each dict has only its "Price" label.
    """
    rows = _run_query("""
        SELECT price_eur_per_kwh,
               COALESCE(flex_up_eur_per_kw, 0.0),
               COALESCE(flex_down_eur_per_kw, 0.0),
               COALESCE(acti_flex_up_eur_per_kwh, 0.0),
               COALESCE(acti_flex_down_eur_per_kwh, 0.0),
               COALESCE(bio_gas_per_kwh, 0.0),
               COALESCE(biomass_eur_per_kwh, 0.0),
               COALESCE(acti_ratio_up, 0.0),
               COALESCE(acti_ratio_down, 0.0)
        FROM day_ahead_market_prices
        WHERE "timestamp" >= %s AND "timestamp" < %s
        ORDER BY "timestamp";
    """, _day_bounds(day))

    prices = [{"Price": ptype} for ptype in PRICE_TYPES]
    for step, values in enumerate(rows):
        for price, value in zip(prices, values):
            price[str(step)] = value

    return prices
