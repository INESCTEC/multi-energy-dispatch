"""
Data loading utilities for the optimization workflow.
Supports two input modes:
  - Excel file (str | Path) — legacy, kept for backwards compatibility
  - dict from DB (build_inputs()) — primary path going forward
"""

import math
import numpy as np
import pandas as pd
from pathlib import Path

from project.helper.helper import logger
from project.helper.exceptions import (
    DataLoadingError, PriceValidationError, ResourceReadingError,
    NodeReadingError, LineReadingError, GridReadingError, ProfileLengthError, MissingDataError,
)
from project.config import (
    REQUIRED_LABELS_PRICES, REQUIRED_FIELDS_BY_TYPE, REQUIRED_FIELDS_NODES,
    REQUIRED_FIELDS_LINES, REQUIRED_FIELDS_GRID, PARAM_SHEET,
    SHEET_ELECTRICAL_LOADS, SHEET_THERMAL_LOADS, SHEET_HYDROGEN_LOADS,
    SHEET_PV, SHEET_WIND, SHEET_HP, COLUMN_MAPPING, SHEET_ELECTRICAL_LOADS_Q,
    SHEET_PV_Q, SHEET_GRID_DIST, SHEET_GRID_TRANS, SHEET_LINES_TRANS,
    SHEET_LINES_DIST, SHEET_NODES_DIST, SHEET_NODES_TRANS, SHEET_PRICES,
    SHEET_DSO_TSO_CONNECTION_LINE, SHEET_CHP, SHEET_BOILER, SHEET_GEO,
    DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM,
)


# json_inputs metadata keys, written by utils.inputs_builder.build_inputs
TARGET_DATE_KEY = "Target date"
LOAD_ERRORS_KEY = "Load errors"

# Series fetched for the target date (the others have no timestamp)
DATED_SERIES = {
    "PV generation", "Wind generation", "GeoExchange", "Hydrogen loads", "Boiler", "CHP",
    "EV Downward Capability", "EV Upward Capability", "EV Cluster Power", "Prices",
}


class ProfileLookup(dict):
    """{Resource_Id: [v0, v1, ...]} for one json_inputs series, remembering the series name."""

    def __init__(self, series: str):
        super().__init__()
        self.series = series


def check_steps(values: list, expected: int, name: str) -> list:
    """
    One daily time series (resource profile or price), unchanged, as a new list.
    Every input must already have `expected` (BIDDING_TIME) steps: nothing is resampled, padded
    or truncated. Any other length (e.g. hourly data with BIDDING_TIME = 96, or an incomplete
    day) raises ProfileLengthError naming `name`.
    """
    n = len(values)
    if n != expected:
        raise ProfileLengthError(f"{name}: found {n} time steps, expected BIDDING_TIME={expected}")
    return list(values)


def clean_cel(cel):
    """
    The one form of a CEL everywhere (resource objects, CEL_Breakdown, result sheets): a string,
    as in the database. 3, "3", " 3 " and Excel's 3.0 are all "3"; non-numeric CELs are kept as
    text; a missing CEL (None, NaN, "") is None.
    """
    if cel is None or (isinstance(cel, float) and cel != cel):
        return None
    text = str(cel).strip()
    if not text:
        return None
    try:
        number = float(text)
    except ValueError:
        return text
    return str(int(number)) if number.is_integer() else text


def positional_series(entry: dict) -> list:
    """The values of a {"0": v, "1": v, ...} entry in order, ignoring non-numeric keys (Resource_Id, Price)."""
    n = sum(1 for k in entry if str(k).isdigit())
    return [entry[str(i)] for i in range(n)]


def parse_profile(value, bidding_time: int) -> list:
    if isinstance(value, str):
        result = [float(x.strip()) for x in value.split(",")]
        return result + [0.0] * max(0, bidding_time - len(result))
    if isinstance(value, (int, float)):
        return [float(value)] * bidding_time
    return [0.0] * bidding_time


class DataLoader:
    """Load and validate input data for the optimization model.

    Parameters
    ----------
    file_name : str | Path | dict
        Either a path to the Excel file, or the dict returned by build_inputs().
    bidding_time : int
        Number of time steps expected in each time-series profile.
    """

    def __init__(self, file_name, bidding_time: int):
        """
        From the build_inputs() dict, ElectricVehicle resources are the datafev clusters the API
        added (add_ev_clusters). From Excel, ElectricVehicle rows are ignored: EVs only come from
        datafev.
        """
        self._db_inputs: dict | None = None
        self._excel_path = None

        if isinstance(file_name, dict):
            self._db_inputs = file_name
        else:
            self._excel_path = file_name

        self.file_name = file_name  # kept for any external code that reads it
        self.bidding_time = bidding_time

        self.data_resources_dist = None
        self.data_resources_trans = None
        self.data_resources_dist_trans = None
        self.data_prices = None
        self.data_nodes_dist = None
        self.data_lines_dist = None
        self.data_grid_dist = None
        self.data_nodes_trans = None
        self.data_lines_trans = None
        self.data_grid_trans = None
        self.data_nodes_dist_trans = None
        self.data_lines_dist_trans = None
        self.data_grid_dist_trans = None
        self.data_boundary_lines = None

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def load_data(self):
        if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            self.data_resources = self._read_resources(is_dist=True)
            self.data_prices = self._read_prices(is_dist=True)
            self.data_nodes_dist = self._read_nodes(is_dist=True)
            self.data_lines_dist = self._read_lines(is_dist=True)
            self.data_grid_dist = self._read_grid(is_dist=True)
            self.data_nodes_trans = None
            self.data_lines_trans = None
            self.data_grid_trans = None
            self.data_nodes_dist_trans = None
            self.data_lines_dist_trans = None
            self.data_grid_dist_trans = None

        elif TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
            self.data_resources = self._read_resources(is_dist=False)
            self.data_prices = self._read_prices(is_dist=False)
            self.data_nodes_dist = None
            self.data_lines_dist = None
            self.data_grid_dist = None
            self.data_nodes_trans = self._read_nodes(is_dist=False)
            self.data_lines_trans = self._read_lines(is_dist=False)
            self.data_grid_trans = self._read_grid(is_dist=False)
            self.data_nodes_dist_trans = None
            self.data_lines_dist_trans = None
            self.data_grid_dist_trans = None

        elif DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
            self.data_resources = self._read_resources(is_dist=True)
            self.data_prices = self._read_prices(is_dist=False)
            self.data_nodes_dist = self._read_nodes(is_dist=True)
            self.data_lines_dist = self._read_lines(is_dist=True)
            self.data_grid_dist = self._read_grid(is_dist=True)
            self.data_nodes_trans = self._read_nodes(is_dist=False)
            self.data_lines_trans = self._read_lines(is_dist=False)
            self.data_grid_trans = self._read_grid(is_dist=False)
            self.data_boundary_lines = self._read_boundary_lines()
            self.data_nodes_dist_trans = self.data_nodes_trans + self.data_nodes_dist
            self.data_lines_dist_trans = self.data_lines_trans + self.data_lines_dist + self.data_boundary_lines
            self.data_grid_dist_trans = self.data_grid_trans

        elif not DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            self.data_resources = self._read_resources(is_dist=True)
            self.data_prices = self._read_prices(is_dist=False)
            self.data_nodes_dist = None
            self.data_lines_dist = None
            self.data_grid_dist = None
            self.data_nodes_trans = None
            self.data_lines_trans = None
            self.data_grid_trans = None
            self.data_boundary_lines = None
            self.data_nodes_dist_trans = None
            self.data_lines_dist_trans = None
            self.data_grid_dist_trans = None

        return (
            self.data_resources, self.data_prices,
            self.data_nodes_dist, self.data_lines_dist, self.data_grid_dist,
            self.data_nodes_trans, self.data_lines_trans, self.data_grid_trans,
            self.data_nodes_dist_trans, self.data_lines_dist_trans, self.data_grid_dist_trans,
        )

    # ------------------------------------------------------------------
    # Router helpers
    # ------------------------------------------------------------------

    @property
    def _from_db(self) -> bool:
        return self._db_inputs is not None

    # ------------------------------------------------------------------
    # Resources
    # ------------------------------------------------------------------

    def _read_resources(self, is_dist: bool) -> list:
        if self._from_db:
            return self._read_resources_from_dict()
        return self._read_resources_from_excel(is_dist)

    def _read_resources_from_dict(self) -> list:
        """
        Build the resource list from the DB dict.

        The DB dict keys used here:
          "Energy resources"  — list of param dicts (one per resource)
          "Electrical loads"  — list of {"Resource_Id": ..., "0": v, "1": v, ...}
          "PV generation"     — same format
          "Wind generation"   — same format
          "HP loads"          — same format
          "CHP"               — same format
          "Boiler"            — same format
          "GeoExchange"       — same format
          "Hydrogen loads"    — same format
        """
        db = self._db_inputs

        # Build lookup tables: {Resource_Id -> [v0, v1, ...]} for each profile type.
        # The full series is kept as stored: its number of steps is checked against BIDDING_TIME
        # only when attached to a resource being optimized (_attach_profile_from_lookup), so a
        # bad series of a resource that is not optimized cannot fail the run.
        def _build_profile_lookup(key: str) -> dict:
            lookup = ProfileLookup(key)
            for entry in db.get(key, []):
                rid = str(entry["Resource_Id"])  # força string
                lookup[rid] = positional_series(entry)
            return lookup

        pv_lookup       = _build_profile_lookup("PV generation")
        wind_lookup     = _build_profile_lookup("Wind generation")
        elec_lookup     = _build_profile_lookup("Electrical loads")
        hp_lookup       = _build_profile_lookup("HP loads")
        chp_lookup      = _build_profile_lookup("CHP")
        boiler_lookup   = _build_profile_lookup("Boiler")
        geo_lookup      = _build_profile_lookup("GeoExchange")
        hydrogen_lookup = _build_profile_lookup("Hydrogen loads")
        ev_downward_lookup = _build_profile_lookup("EV Downward Capability")
        ev_upward_lookup = _build_profile_lookup("EV Upward Capability")
        ev_cluster_power_lookup = _build_profile_lookup("EV Cluster Power")
        # Q profiles — not yet in DB, default to zeros
        pv_q_lookup     = {}
        elec_q_lookup   = {}

        resource_list = []
        for raw in db.get("Energy resources", []):
            # Apply the same COLUMN_MAPPING the Excel path uses
            resource_data = {}
            for db_key, value in raw.items():
                mapped = COLUMN_MAPPING.get(db_key, db_key)
                resource_data[mapped] = value

            # Normalise node id and CEL
            resource_data["resource_node"] = self._clean_id(
                resource_data.get("ResourceNode") or resource_data.get("resource_node")
            )
            resource_data["resource_cel"] = clean_cel(resource_data.get("resource_cel"))

            resource_type   = resource_data.get("ResourceType")
            resource_number = str(resource_data.get("Resource_Id"))

            try:
                if resource_type == "PV":
                    self._attach_profile_from_lookup(
                        resource_data, pv_lookup, resource_number, "profile")
                    self._attach_profile_from_lookup(
                        resource_data, pv_q_lookup, resource_number, "profile_Q",
                        default_zeros=True)

                elif resource_type == "WindGenerator":
                    self._attach_profile_from_lookup(
                        resource_data, wind_lookup, resource_number, "profile")

                elif resource_type == "ElectricalLoad":
                    self._attach_profile_from_lookup(
                        resource_data, elec_lookup, resource_number,
                        "profile_electrical_load")
                    self._attach_profile_from_lookup(
                        resource_data, elec_q_lookup, resource_number,
                        "profile_electrical_load_Q", default_zeros=True)

                elif resource_type == "HydrogenLoad":
                    self._attach_profile_from_lookup(
                        resource_data, hydrogen_lookup, resource_number,
                        "profile_hydrogen_load")

                elif resource_type == "HeatPump":
                    self._attach_profile_from_lookup(
                        resource_data, hp_lookup, resource_number, "load")

                elif resource_type == "CHP":
                    self._attach_profile_from_lookup(
                        resource_data, chp_lookup, resource_number, "load")

                elif resource_type == "Boiler":
                    self._attach_profile_from_lookup(
                        resource_data, boiler_lookup, resource_number, "load")

                elif resource_type == "GeoExchange":
                    self._attach_profile_from_lookup(
                        resource_data, geo_lookup, resource_number, "load")

                elif resource_type == "ElectricVehicle":
                    self._attach_profile_from_lookup(
                        resource_data, ev_downward_lookup, resource_number, "profile_downward")
                    self._attach_profile_from_lookup(
                        resource_data, ev_upward_lookup, resource_number, "profile_upward")
                    self._attach_profile_from_lookup(
                        resource_data, ev_cluster_power_lookup, resource_number, "profile_cluster_power")

                self._validate_resource(resource_data, resource_number)
                resource_list.append(resource_data)

            except Exception as e:
                logger.error(f"Error initialising resource {resource_number}: {e}")
                raise ResourceReadingError(
                    f"Error initialising resource {resource_number}: {e}")

        return resource_list

    def _read_resources_from_excel(self, is_dist: bool) -> list:
        """Original Excel-based reader — unchanged."""
        label = "dist" if is_dist else "trans"
        sheets = {
            "params":            PARAM_SHEET,
            "electrical_load":   SHEET_ELECTRICAL_LOADS,
            "electrical_load_Q": SHEET_ELECTRICAL_LOADS_Q,
            "thermal_load":      SHEET_THERMAL_LOADS,
            "hydrogen_load":     SHEET_HYDROGEN_LOADS,
            "pv":                SHEET_PV,
            "pv_Q":              SHEET_PV_Q,
            "wind":              SHEET_WIND,
            "hp":                SHEET_HP,
            "chp":               SHEET_CHP,
            "boiler":            SHEET_BOILER,
            "geo":               SHEET_GEO,
        }
        try:
            dfs = {key: pd.read_excel(self._excel_path, sheet_name=sheet, engine="openpyxl")
                   for key, sheet in sheets.items()}
            dfs["params"].rename(columns=COLUMN_MAPPING, inplace=True)
        except Exception as e:
            logger.error(f"Error reading resource sheets ({label}): {e}")
            raise DataLoadingError(f"Error reading resource sheets ({label}): {e}")

        resource_list = []
        for _, param_row in dfs["params"].iterrows():
            resource_data = param_row.to_dict()
            resource_data["resource_node"] = self._clean_id(resource_data.get("resource_node"))
            resource_data["resource_cel"] = clean_cel(resource_data.get("resource_cel"))
            resource_type   = resource_data.get("ResourceType")
            resource_number = resource_data.get("Resource_Id")

            if resource_type == "ElectricVehicle":
                logger.warning(f"ElectricVehicle resource {resource_number} in the Excel file is "
                               f"ignored: EVs only come from datafev")
                continue

            try:
                if resource_type == "PV":
                    self._attach_profile(resource_data, dfs["pv"],   resource_number, "profile")
                    self._attach_profile(resource_data, dfs["pv_Q"], resource_number, "profile_Q")
                elif resource_type == "WindGenerator":
                    self._attach_profile(resource_data, dfs["wind"], resource_number, "profile")
                elif resource_type == "ElectricalLoad":
                    self._attach_profile(resource_data, dfs["electrical_load"],   resource_number, "profile_electrical_load")
                    self._attach_profile(resource_data, dfs["electrical_load_Q"], resource_number, "profile_electrical_load_Q")
                elif resource_type == "ThermalLoad":
                    self._attach_profile(resource_data, dfs["thermal_load"], resource_number, "profile_thermal_load")
                elif resource_type == "HydrogenLoad":
                    self._attach_profile(resource_data, dfs["hydrogen_load"], resource_number, "profile_hydrogen_load")
                elif resource_type == "HeatPump":
                    self._attach_profile(resource_data, dfs["hp"],     resource_number, "load")
                elif resource_type == "CHP":
                    self._attach_profile(resource_data, dfs["chp"],    resource_number, "load")
                elif resource_type == "Boiler":
                    self._attach_profile(resource_data, dfs["boiler"], resource_number, "load")
                elif resource_type == "GeoExchange":
                    self._attach_profile(resource_data, dfs["geo"],    resource_number, "load")

                self._validate_resource(resource_data, resource_number)
                resource_list.append(resource_data)

            except Exception as e:
                logger.error(f"Error initializing resource {resource_number}: {e}")
                raise ResourceReadingError(f"Error initializing resource {resource_number}: {e}")

        return resource_list

    # ------------------------------------------------------------------
    # Prices
    # ------------------------------------------------------------------

    def _read_prices(self, is_dist: bool) -> dict:
        if self._from_db:
            return self._read_prices_from_dict()
        return self._read_prices_from_excel(is_dist)

    def _read_prices_from_dict(self) -> dict:
        """
        The DB returns a list like:
          [{"Price": "Energy", "0": 0.12, "1": 0.11, ...}, ...]
        Convert to {"Energy": [0.12, 0.11, ...], ...}
        """
        prices = {}
        for entry in self._db_inputs.get("Prices", []):
            label = entry["Price"]
            series = positional_series(entry)
            if not series:
                raise MissingDataError(self._missing_data_message("Prices") + f" (price '{label}')")
            prices[label] = check_steps(series, self.bidding_time, f"price '{label}'")
        if not prices:  # the Prices load failed (no entries at all)
            raise MissingDataError(self._missing_data_message("Prices"))

        self._validate_prices(prices)
        return prices

    def _read_prices_from_excel(self, is_dist: bool) -> dict:
        label = "dist" if is_dist else "trans"
        try:
            raw_df = pd.read_excel(self._excel_path, sheet_name=SHEET_PRICES,
                                   engine="openpyxl", header=None)
        except Exception as e:
            logger.error(f"Error reading prices sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading prices sheet ({label}): {e}")

        raw_df = raw_df.transpose()
        raw_df.columns = raw_df.iloc[0]
        raw_df = raw_df[1:]
        raw_df.set_index(raw_df.columns[0], inplace=True)
        prices = raw_df.astype(float).to_dict(orient="list")
        prices = {label: check_steps([v for v in series if not pd.isna(v)], self.bidding_time,
                                     f"price '{label}'")
                  for label, series in prices.items()}
        self._validate_prices(prices)
        return prices

    # ------------------------------------------------------------------
    # Grid
    # ------------------------------------------------------------------

    def _read_grid(self, is_dist: bool) -> list:
        if self._from_db:
            return self._read_grid_from_dict(is_dist)
        return self._read_grid_from_excel(is_dist)

    def _read_grid_from_dict(self, is_dist: bool) -> list:
        key = "GRID DSO" if is_dist else "GRID TSO"
        grid_data = []
        for row in self._db_inputs.get(key, []):
            grid_obj = {
                "s_base":          float(row["S_base(MVA)"]),
                # DB does not yet supply these — use safe defaults
                "power_factor":    float(row.get("power_factor", 1.0)),
                "v_max":           float(row.get("V_max(p.u)", 1.05)),
                "v_min":           float(row.get("V_min(p.u)", 0.95)),
                "is_transmission": row["is_transmission"],
            }
            try:
                self._validate_grid(grid_obj)
                grid_data.append(grid_obj)
            except Exception as e:
                label = "dist" if is_dist else "trans"
                logger.error(f"Error validating grid ({label}): {e}")
                raise GridReadingError(f"Error validating grid ({label}): {e}")
        return grid_data

    def _read_grid_from_excel(self, is_dist: bool) -> list:
        sheet = SHEET_GRID_DIST if is_dist else SHEET_GRID_TRANS
        label = "dist" if is_dist else "trans"
        try:
            grid_df = pd.read_excel(self._excel_path, sheet_name=sheet, engine="openpyxl")
        except Exception as e:
            logger.error(f"Error reading grid sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading grid sheet ({label}): {e}")

        grid_data = []
        for _, row in grid_df.iterrows():
            grid_obj = {
                "s_base":          float(row["S_base(MVA)"]),
                "power_factor":    float(row["Power_factor"]),
                "v_max":           float(row["V_max(p.u)"]),
                "v_min":           float(row["V_min(p.u)"]),
                "is_transmission": row["is_transmission"],
            }
            try:
                self._validate_grid(grid_obj)
                grid_data.append(grid_obj)
            except Exception as e:
                logger.error(f"Error validating grid ({label}): {e}")
                raise GridReadingError(f"Error validating grid ({label}): {e}")
        return grid_data

    # ------------------------------------------------------------------
    # Nodes
    # ------------------------------------------------------------------

    def _read_nodes(self, is_dist: bool) -> list:
        if self._from_db:
            return self._read_nodes_from_dict(is_dist)
        return self._read_nodes_from_excel(is_dist)

    def _read_nodes_from_dict(self, is_dist: bool) -> list:
        key = "Nodes DSO" if is_dist else "Nodes TSO"
        nodes_data = []
        for row in self._db_inputs.get(key, []):
            node_data = {
                "node_id":    self._clean_id(row["Node_id"]),
                "type":       int(row["Node_type"]),
                "v_base":     float(row["V_base(kV)"]),
                "v_setpoint": float(row.get("V_setpoint(p.u)", 1.0)),
                "v_min":      float(row.get("V_min(pu)", 0.95)),
                "v_max":      float(row.get("V_max(pu)", 1.05)),
                "gs":         float(row.get("Gs", 0.0)),
                "bs":         float(row.get("Bs", 0.0)),
                "Slack":      bool(row.get("Slack", False)),
                "p_gen":      list(row.get("p_gen", [0.0] * self.bidding_time)),
                "q_gen":      list(row.get("q_gen", [0.0] * self.bidding_time)),
                "p_load":     list(row.get("p_load", [0.0] * self.bidding_time)),
                "q_load":     list(row.get("q_load", [0.0] * self.bidding_time)),
            }
            try:
                self._validate_node(node_data)
                nodes_data.append(node_data)
            except Exception as e:
                logger.error(f"Error validating node {node_data.get('node_id')}: {e}")
                raise NodeReadingError(f"Error validating node {node_data.get('node_id')}: {e}")
        return nodes_data

    def _read_nodes_from_excel(self, is_dist: bool) -> list:
        sheet = SHEET_NODES_DIST if is_dist else SHEET_NODES_TRANS
        label = "dist" if is_dist else "trans"
        try:
            nodes_df = pd.read_excel(self._excel_path, sheet_name=sheet, engine="openpyxl")
        except Exception as e:
            logger.error(f"Error reading nodes sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading nodes sheet ({label}): {e}")

        nodes_data = []
        for _, row in nodes_df.iterrows():
            node_data = {
                "node_id":    self._clean_id(row["Node_id"]),
                "type":       int(row["Type"]),
                "v_base":     float(row["V_base(kV)"]),
                "v_setpoint": float(row["V_setpoint(p.u)"]),
                "v_min":      float(row["v_min"]),
                "v_max":      float(row["v_max"]),
                "gs":         float(row["Gs"]),
                "bs":         float(row["Bs"]),
                "Slack":      bool(row.get("Slack", 0)),
                "p_gen":      parse_profile(row["p_gen"],  self.bidding_time),
                "q_gen":      parse_profile(row["q_gen"],  self.bidding_time),
                "p_load":     parse_profile(row["p_load"], self.bidding_time),
                "q_load":     parse_profile(row["q_load"], self.bidding_time),
            }
            try:
                self._validate_node(node_data)
                nodes_data.append(node_data)
            except Exception as e:
                logger.error(f"Error validating node {node_data.get('node_id')}: {e}")
                raise NodeReadingError(f"Error validating node {node_data.get('node_id')}: {e}")
        return nodes_data

    # ------------------------------------------------------------------
    # Lines
    # ------------------------------------------------------------------

    def _read_lines(self, is_dist: bool) -> list:
        if self._from_db:
            return self._read_lines_from_dict(is_dist)
        return self._read_lines_from_excel(is_dist)

    def _read_lines_from_dict(self, is_dist: bool) -> list:
        key = "Lines DSO" if is_dist else "Lines TSO"
        return self._parse_lines_list(self._db_inputs.get(key, []))

    def _read_boundary_lines(self) -> list:
        if self._from_db:
            return self._parse_lines_list(self._db_inputs.get("Line Connect", []))
        return self._read_boundary_lines_from_excel()

    def _parse_lines_list(self, rows: list) -> list:
        """Shared parser for any list of line dicts (DSO, TSO, boundary)."""
        lines_data = []
        for row in rows:
            line_data = {
                "line_id":     self._clean_id(row["Line_id"]),
                "lines_nodes": (self._clean_id(row["From"]), self._clean_id(row["To"])),
                "fbus":        self._clean_id(row["From"]),
                "tbus":        self._clean_id(row["To"]),
                "R":           float(row["R_(pu)"]),
                "X":           float(row["X_(pu)"]),
                "B":           float(row["B_charging_(pu)"]),
                "s_max":       float(row["S_max(MVA)"]),
                "status":      float(row.get("Status", 1)),
                "transformer": row["Transformer"],
                "ratio":       row["Ratio"],
                "r_min":       row["R_min"],
                "r_max":       row["R_max"],
                "n_tap_pos":   int(row["N_tap_pos"]),
                "vmag_reg":    row["vmag_reg"],
            }
            try:
                self._validate_line(line_data)
                lines_data.append(line_data)
            except Exception as e:
                logger.error(f"Error validating line {line_data.get('line_id')}: {e}")
                raise LineReadingError(f"Error validating line {line_data.get('line_id')}: {e}")
        return lines_data

    def _read_boundary_lines_from_excel(self) -> list:
        try:
            lines_df = pd.read_excel(self._excel_path,
                                     sheet_name=SHEET_DSO_TSO_CONNECTION_LINE,
                                     engine="openpyxl")
        except Exception as e:
            logger.error(f"Error reading boundary lines sheet: {e}")
            raise DataLoadingError(f"Error reading boundary lines sheet: {e}")
        return self._parse_lines_df(lines_df)

    def _read_lines_from_excel(self, is_dist: bool) -> list:
        sheet = SHEET_LINES_DIST if is_dist else SHEET_LINES_TRANS
        label = "dist" if is_dist else "trans"
        try:
            lines_df = pd.read_excel(self._excel_path, sheet_name=sheet, engine="openpyxl")
        except Exception as e:
            logger.error(f"Error reading lines sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading lines sheet ({label}): {e}")
        return self._parse_lines_df(lines_df)

    def _parse_lines_df(self, lines_df: pd.DataFrame) -> list:
        lines_data = []
        for _, row in lines_df.iterrows():
            line_data = {
                "line_id":     self._clean_id(row["Line_id"]),
                "lines_nodes": (self._clean_id(row["From"]), self._clean_id(row["To"])),
                "fbus":        self._clean_id(row["From"]),
                "tbus":        self._clean_id(row["To"]),
                "R":           float(row["R_(pu)"]),
                "X":           float(row["X_(pu)"]),
                "B":           float(row["B_charging_(pu)"]),
                "s_max":       float(row["S_max(MVA)"]),
                "status":      float(row["Status"]),
                "transformer": row["Transformer"],
                "ratio":       row["Ratio"],
                "r_min":       row["R_min"],
                "r_max":       row["R_max"],
                "n_tap_pos":   int(row["N_tap_pos"]),
                "vmag_reg":    row["vmag_reg"],
            }
            try:
                self._validate_line(line_data)
                lines_data.append(line_data)
            except Exception as e:
                logger.error(f"Error validating line {line_data.get('line_id')}: {e}")
                raise LineReadingError(f"Error validating line {line_data.get('line_id')}: {e}")
        return lines_data

    # ------------------------------------------------------------------
    # Profile helpers
    # ------------------------------------------------------------------

    def _attach_profile_from_lookup(self, resource_data: dict, lookup: dict,
                                    resource_number, key: str,
                                    default_zeros: bool = False):
        """Attach a time-series profile from a pre-built lookup dict."""
        if resource_number not in lookup:
            if default_zeros:
                resource_data[key] = [0.0] * self.bidding_time
                return
            if isinstance(lookup, ProfileLookup):
                # The caller prefixes "Error initialising resource <id>: "
                raise MissingDataError(self._missing_data_message(lookup.series))
            return
        # The caller (_read_resources_from_dict) prefixes "Error initialising resource <id>: "
        profile = check_steps(lookup[resource_number], self.bidding_time, f"'{key}'")
        self._validate_profile_values(profile)
        resource_data[key] = profile

    def _missing_data_message(self, series: str) -> str:
        """Why `series` has no data: the database load failed, or no rows on the target date."""
        db = self._db_inputs or {}
        load_error = db.get(LOAD_ERRORS_KEY, {}).get(series)
        if load_error:
            return f"'{series}' could not be loaded from the database: {load_error}"
        target_date = db.get(TARGET_DATE_KEY)
        if series in DATED_SERIES and target_date:
            return f"no '{series}' data on {target_date} (UTC)"
        return f"no '{series}' data"

    def _attach_profile(self, resource_data: dict, df: pd.DataFrame,
                        resource_number, key: str):
        """Attach a profile from an Excel DataFrame (legacy)."""
        if df.empty or resource_number not in df["Resource_Id"].values:
            return
        row = df[df["Resource_Id"] == resource_number]
        profile = row.iloc[0, 1:].dropna().tolist()  # trailing empty cells of shorter rows
        profile = check_steps(profile, self.bidding_time, f"'{key}'")
        self._validate_profile_values(profile)
        resource_data[key] = profile

    # ------------------------------------------------------------------
    # Validation (unchanged)
    # ------------------------------------------------------------------

    @staticmethod
    def _clean_id(node_id) -> str:
        try:
            return str(int(float(node_id)))
        except (ValueError, TypeError):
            return str(node_id)

    def _validate_resource(self, resource_data: dict, resource_number: int):
        rtype = resource_data.get("ResourceType")
        if not rtype:
            raise ResourceReadingError(f"Missing ResourceType in resource {resource_number}")
        required_fields = REQUIRED_FIELDS_BY_TYPE.get(rtype)
        if required_fields is None:
            raise ResourceReadingError(f"Unknown resource type: {rtype}")

        def _is_missing(value) -> bool:
            if value is None:
                return True
            if isinstance(value, float) and math.isnan(value):
                return True
            return False

        missing = [k for k in required_fields if _is_missing(resource_data.get(k))]
        if missing:
            raise ResourceReadingError(
                f"Missing fields for {rtype} resource {resource_number}: {missing}")

    @staticmethod
    def _validate_profile_values(profile):
        """NaN guard. The number of steps is checked before, by check_steps."""
        if np.any(np.isnan(profile)):
            raise ResourceReadingError(f"Profile contains NaN values: {profile}")

    def _validate_prices(self, prices: dict) -> None:
        """Required labels. Every series already has BIDDING_TIME steps (check_steps)."""
        missing = [label for label in REQUIRED_LABELS_PRICES if label not in prices]
        if missing:
            raise PriceValidationError(f"Missing price labels: {missing}")

    def _validate_node(self, node_data: dict):
        missing = [
            k for k in REQUIRED_FIELDS_NODES
            if k not in node_data or (
                not isinstance(node_data[k], list) and pd.isna(node_data[k]))
        ]
        if missing:
            raise NodeReadingError(
                f"Missing fields in node {node_data.get('node_id')}: {missing}")

    def _validate_line(self, line_data: dict):
        missing = [
            k for k in REQUIRED_FIELDS_LINES
            if k not in line_data or pd.isna(line_data[k])
        ]
        if missing:
            raise LineReadingError(
                f"Missing fields in line {line_data.get('line_id')}: {missing}")

    def _validate_grid(self, grid_data: dict):
        missing = [
            k for k in REQUIRED_FIELDS_GRID
            if k not in grid_data or pd.isna(grid_data[k])
        ]
        if missing:
            raise GridReadingError(f"Missing fields in grid: {missing}")