"""
Data loading utilities for the optimization workflow.

This module reads:
- Resource parameters and time-series profiles from specific Excel sheets.
- Market/price series from a "Prices" sheet.

It validates:
- Required columns per resource type (see config.REQUIRED_FIELDS_BY_TYPE).
- Profile lengths match the configured bidding horizon.
- Price labels exist (config.REQUIRED_LABELS_PRICES), lengths are consistent,
  and match the bidding horizon.

Raises:
- DataLoadingError, PriceValidationError, ResourceReadingError
  for recoverable, user-actionable input issues.
"""

import pandas as pd
import numpy as np
import math
from helper.helper import log_and_print
from helper.exceptions import DataLoadingError, PriceValidationError, ResourceReadingError, NodeReadingError, \
    LineReadingError, GridReadingError
from project.config import (REQUIRED_LABELS_PRICES, REQUIRED_FIELDS_BY_TYPE, REQUIRED_FIELDS_NODES,
                            REQUIRED_FIELDS_LINES,
                            REQUIRED_FIELDS_GRID, PARAM_SHEET, SHEET_ELECTRICAL_LOADS, SHEET_THERMAL_LOADS,
                            SHEET_HYDROGEN_LOADS, SHEET_PV, SHEET_WIND, SHEET_HP, COLUMN_MAPPING,
                            SHEET_ELECTRICAL_LOADS_Q,
                            SHEET_PV_Q, SHEET_CHP, SHEET_GRID_DIST, SHEET_GRID_TRANS, SHEET_LINES_TRANS,
                            SHEET_LINES_DIST,
                            SHEET_NODES_DIST, SHEET_NODES_TRANS, SHEET_PRICES, SHEET_DSO_TSO_CONNECTION_LINE,
                            SHEET_BOILER,
                            SHEET_GEO)
from project.config import DISTRIBUTION_SYSTEM, TRANSMISSION_SYSTEM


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
    file_name : str | os.PathLike
        Path to the Excel file containing all required sheets.
    bidding_time : int
        Number of time steps expected in each time-series profile and price vector.

    Attributes
    ----------
    file_name : str | os.PathLike
        Path to the Excel file.
    data_resources : list[dict] | None
        Parsed and validated resource objects (flat dicts).
    data_prices : dict[str, list[float]] | None
        Parsed and validated price series.
    bidding_time : int
        Expected horizon length for all time-series inputs.
    """

    def __init__(self, file_name: str, bidding_time: int):
        self.file_name = file_name
        self.data_resources = None
        self.data_prices = None
        self.bidding_time = bidding_time
        self.data_nodes_dist = None
        self.data_lines_dist = None
        self.data_grid_dist = None
        self.data_nodes_trans = None
        self.data_lines_trans = None
        self.data_grid_trans = None

        self.data_grid_dist_trans = None
        self.data_nodes_dist_trans = None
        self.data_lines_dist_trans = None
        self.data_boundary_lines = None

    def load_data(self):
        """Load and validate resource and price data from the Excel file."""
        # Resources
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

    @staticmethod
    def _clean_id(node_id) -> str:
        try:
            return str(int(float(node_id)))  # 7.0 → '7', 'bus_3' → raise → 'bus_3'
        except (ValueError, TypeError):
            return str(node_id)

    def _read_resources(self, is_dist: bool) -> list:
        label = "dist" if is_dist else "trans"

        sheets = {
            "params": PARAM_SHEET,
            "electrical_load": SHEET_ELECTRICAL_LOADS,
            "electrical_load_Q": SHEET_ELECTRICAL_LOADS_Q,
            "thermal_load": SHEET_THERMAL_LOADS,
            "hydrogen_load": SHEET_HYDROGEN_LOADS,
            "pv": SHEET_PV if is_dist else SHEET_PV,
            "pv_Q": SHEET_PV_Q if is_dist else SHEET_PV_Q,
            "wind": SHEET_WIND if is_dist else SHEET_WIND,
            "hp": SHEET_HP if is_dist else SHEET_HP,
            "chp": SHEET_CHP if is_dist else SHEET_CHP,
            "boiler": SHEET_BOILER if is_dist else SHEET_BOILER,
            "geo": SHEET_GEO if is_dist else SHEET_GEO,
        }

        try:
            dfs = {key: pd.read_excel(self.file_name, sheet_name=sheet, engine="openpyxl")
                   for key, sheet in sheets.items()}
            dfs["params"].rename(columns=COLUMN_MAPPING, inplace=True)
        except Exception as e:
            log_and_print(f"Error reading resource sheets ({label}): {e}")
            raise DataLoadingError(f"Error reading resource sheets ({label}): {e}")

        resource_list = []

        for _, param_row in dfs["params"].iterrows():
            resource_data = param_row.to_dict()
            resource_data["resource_node"] = self._clean_id(resource_data.get("resource_node"))
            resource_type = resource_data.get("ResourceType")
            resource_number = resource_data.get("Resource_Id")

            if resource_type == "ElectricVehicle":  # EVs only come from datafev (the API)
                log_and_print(f"ElectricVehicle resource {resource_number} in the Excel file is "
                              f"ignored: EVs only come from datafev")
                continue

            try:
                if resource_type == "PV":
                    self._attach_profile(resource_data, dfs["pv"], resource_number, "profile")
                    self._attach_profile(resource_data, dfs["pv_Q"], resource_number, "profile_Q")

                elif resource_type == "WindGenerator":
                    self._attach_profile(resource_data, dfs["wind"], resource_number, "profile")

                elif resource_type == "ElectricalLoad":
                    self._attach_profile(resource_data, dfs["electrical_load"], resource_number,
                                         "profile_electrical_load")
                    self._attach_profile(resource_data, dfs["electrical_load_Q"], resource_number,
                                         "profile_electrical_load_Q")

                elif resource_type == "ThermalLoad":
                    self._attach_profile(resource_data, dfs["thermal_load"], resource_number, "profile_thermal_load")

                elif resource_type == "HydrogenLoad":
                    self._attach_profile(resource_data, dfs["hydrogen_load"], resource_number, "profile_hydrogen_load")

                elif resource_type == "HeatPump":
                    self._attach_profile(resource_data, dfs["hp"], resource_number, "load")

                elif resource_type == "CHP":
                    self._attach_profile(resource_data, dfs["chp"], resource_number, "load")

                elif resource_type == "Boiler":
                    self._attach_profile(resource_data, dfs["boiler"], resource_number, "load")

                elif resource_type == "GeoExchange":
                    self._attach_profile(resource_data, dfs["geo"], resource_number, "load")

                self._validate_resource(resource_data, resource_number)
                resource_list.append(resource_data)

            except Exception as e:
                log_and_print(f"Error initializing resource {resource_number}: {e}")
                raise ResourceReadingError(f"Error initializing resource {resource_number}: {e}")

        return resource_list

    def _attach_profile(self, resource_data: dict, df: pd.DataFrame, resource_number, key: str):
        if df.empty or resource_number not in df["Resource_Id"].values:
            return
        row = df[df["Resource_Id"] == resource_number]
        profile = row.iloc[0, 1:].tolist()
        self._validate_profile_length(profile)
        resource_data[key] = profile

    def _read_prices(self, is_dist: bool) -> dict:
        sheet = SHEET_PRICES
        label = "dist" if is_dist else "trans"

        try:
            raw_df = pd.read_excel(self.file_name, sheet_name=sheet, engine="openpyxl", header=None)
        except Exception as e:
            log_and_print(f"Error reading prices sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading prices sheet ({label}): {e}")

        raw_df = raw_df.transpose()
        raw_df.columns = raw_df.iloc[0]
        raw_df = raw_df[1:]
        raw_df.set_index(raw_df.columns[0], inplace=True)
        prices = raw_df.astype(float).to_dict(orient="list")

        self._validate_prices(prices)
        return prices

    def _read_grid(self, is_dist: bool) -> list:
        sheet = SHEET_GRID_DIST if is_dist else SHEET_GRID_TRANS
        label = "dist" if is_dist else "trans"

        try:
            grid_df = pd.read_excel(self.file_name, sheet_name=sheet, engine="openpyxl")
        except Exception as e:
            log_and_print(f"Error reading grid sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading grid sheet ({label}): {e}")

        grid_data = []
        for _, row in grid_df.iterrows():
            grids_data = {
                "s_base": float(row["S_base(MVA)"]),
                "is_transmission": row["is_transmission"],
            }
            try:
                self._validate_grid(grids_data)
                grid_data.append(grids_data)
            except Exception as e:
                log_and_print(f"Error validating grid ({label}): {e}")
                raise GridReadingError(f"Error validating grid ({label}): {e}")

        return grid_data

    def read_grid(self) -> tuple[list, list, list]:
        """
        Returns
        -------
        grid_dist : list | None
        grid_trans : list | None
        grid_dist_trans : list | None
        """
        grid_dist = grid_trans = grid_dist_trans = None

        if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            grid_dist = self._read_grid(is_dist=True)

        elif TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
            grid_trans = self._read_grid(is_dist=False)

        elif DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
            grid_dist = self._read_grid(is_dist=True)
            grid_trans = self._read_grid(is_dist=False)
            grid_dist_trans = grid_dist + grid_trans

        return grid_dist, grid_trans, grid_dist_trans

    def _read_nodes(self, is_dist: bool) -> list:
        sheet = SHEET_NODES_DIST if is_dist else SHEET_NODES_TRANS
        label = "dist" if is_dist else "trans"

        try:
            nodes_df = pd.read_excel(self.file_name, sheet_name=sheet, engine="openpyxl")
        except Exception as e:
            log_and_print(f"Error reading nodes sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading nodes sheet ({label}): {e}")

        nodes_data = []
        for _, row in nodes_df.iterrows():
            node_data = {
                "node_id": self._clean_id(row["Node_id"]),
                "type": int(row["Type"]),
                "v_base": float(row["V_base(kV)"]),
                "v_setpoint": float(row["V_setpoint(p.u)"]),
                "v_min": float(row["v_min"]),
                "v_max": float(row["v_max"]),
                "gs": float(row["Gs"]),
                "bs": float(row["Bs"]),
                "Slack": bool(row.get("Slack", 0)),
                "p_gen": parse_profile(row["p_gen"], self.bidding_time),
                "q_gen": parse_profile(row["q_gen"], self.bidding_time),
                "p_load": parse_profile(row["p_load"], self.bidding_time),
                "q_load": parse_profile(row["q_load"], self.bidding_time),
            }
            try:
                self._validate_node(node_data)
                nodes_data.append(node_data)
            except Exception as e:
                log_and_print(f"Error validating node {node_data.get('node_id')}: {e}")
                raise NodeReadingError(f"Error validating node {node_data.get('node_id')}: {e}")
        return nodes_data

    def read_nodes(self) -> tuple[list, list, list]:
        """
        Read node data according to active systems.

        Returns
        -------
        nodes_dist : list | None
        nodes_trans : list | None
        nodes_dist_trans : list | None  — combined (trans + dist) when both active
        """
        nodes_dist = nodes_trans = nodes_dist_trans = None

        if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            nodes_dist = self._read_nodes(is_dist=True)

        elif TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
            nodes_trans = self._read_nodes(is_dist=False)

        elif DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
            nodes_dist = self._read_nodes(is_dist=True)
            nodes_trans = self._read_nodes(is_dist=False)
            nodes_dist_trans = nodes_trans + nodes_dist

        return nodes_dist, nodes_trans, nodes_dist_trans

    def _read_lines(self, is_dist: bool) -> list:
        sheet = SHEET_LINES_DIST if is_dist else SHEET_LINES_TRANS
        label = "dist" if is_dist else "trans"

        try:
            lines_df = pd.read_excel(self.file_name, sheet_name=sheet, engine="openpyxl")
        except Exception as e:
            log_and_print(f"Error reading lines sheet ({label}): {e}")
            raise DataLoadingError(f"Error reading lines sheet ({label}): {e}")

        lines_data = []
        for _, row in lines_df.iterrows():
            line_data = {
                "line_id": self._clean_id(row["Line_id"]),
                "lines_nodes": (self._clean_id(row["From"]), self._clean_id(row["To"])),
                "fbus": self._clean_id(row["From"]),
                "tbus": self._clean_id(row["To"]),
                "R": float(row["R_(pu)"]),
                "X": float(row["X_(pu)"]),
                "B": float(row["B_charging_(pu)"]),
                "s_max": float(row["S_max(MVA)"]),
                "status": float(row["Status"]),
                "transformer": row["Transformer"],
                "ratio": row["Ratio"],
                "r_min": row["R_min"],
                "r_max": row["R_max"],
                "n_tap_pos": int(row["N_tap_pos"]),
                "vmag_reg": row["vmag_reg"],
            }
            try:
                self._validate_line(line_data)
                lines_data.append(line_data)
            except Exception as e:
                log_and_print(f"Error validating line {line_data.get('line_id')}: {e}")
                raise LineReadingError(f"Error validating line {line_data.get('line_id')}: {e}")
        return lines_data

    def read_lines(self) -> tuple[list, list, list]:
        """
        Returns
        -------
        lines_dist : list | None
        lines_trans : list | None
        lines_dist_trans : list | None
        """
        lines_dist = lines_trans = lines_dist_trans = None

        if DISTRIBUTION_SYSTEM and not TRANSMISSION_SYSTEM:
            lines_dist = self._read_lines(is_dist=True)

        elif TRANSMISSION_SYSTEM and not DISTRIBUTION_SYSTEM:
            lines_trans = self._read_lines(is_dist=False)

        elif DISTRIBUTION_SYSTEM and TRANSMISSION_SYSTEM:
            lines_dist = self._read_lines(is_dist=True)
            lines_trans = self._read_lines(is_dist=False)
            lines_dist_trans = lines_trans + lines_dist

        return lines_dist, lines_trans, lines_dist_trans

    def _read_boundary_lines(self) -> list:
        """Read the DSO-TSO boundary connection line sheet."""
        try:
            lines_df = pd.read_excel(self.file_name, sheet_name=SHEET_DSO_TSO_CONNECTION_LINE, engine="openpyxl")
        except Exception as e:
            log_and_print(f"Error reading boundary lines sheet: {e}")
            raise DataLoadingError(f"Error reading boundary lines sheet: {e}")

        lines_data = []
        for _, row in lines_df.iterrows():
            line_data = {
                "line_id": self._clean_id(row["Line_id"]),
                "lines_nodes": (self._clean_id(row["From"]), self._clean_id(row["To"])),
                "fbus": self._clean_id(row["From"]),
                "tbus": self._clean_id(row["To"]),
                "R": float(row["R_(pu)"]),
                "X": float(row["X_(pu)"]),
                "B": float(row["B_charging_(pu)"]),
                "s_max": float(row["S_max(MVA)"]),
                "status": float(row["Status"]),
                "transformer": row["Transformer"],
                "ratio": row["Ratio"],
                "r_min": row["R_min"],
                "r_max": row["R_max"],
                "n_tap_pos": int(row["N_tap_pos"]),
                "vmag_reg": row["vmag_reg"],
            }
            try:
                self._validate_line(line_data)
                lines_data.append(line_data)
            except Exception as e:
                log_and_print(f"Error validating boundary line {line_data.get('line_id')}: {e}")
                raise LineReadingError(f"Error validating boundary line {line_data.get('line_id')}: {e}")

        return lines_data



    def _validate_resource(self, resource_data: dict, resource_number: int):
        """Validate resource type and required fields (presence and NaN checks)."""
        rtype = resource_data.get("ResourceType")
        if not rtype:
            log_and_print(f"Missing ResourceType in resource {resource_number}")
            raise ResourceReadingError(f"Missing ResourceType in resource {resource_number}")

        required_fields = REQUIRED_FIELDS_BY_TYPE.get(rtype)
        if not required_fields:
            log_and_print(f"Unknown resource type: {rtype}")
            raise ResourceReadingError(f"Unknown resource type: {rtype}")

        def _is_missing(value) -> bool:
            if value is None:
                return True
            if isinstance(value, float) and math.isnan(value):
                return True
            return False

        missing_fields = [key for key in required_fields if _is_missing(resource_data.get(key))]
        if missing_fields:
            log_and_print(f"Missing fields for {rtype} resource {resource_number}: {missing_fields}")
            raise ResourceReadingError(
                f"Missing fields for {rtype} resource {resource_number}: {missing_fields}"
            )

    def _validate_node(self, node_data: dict):
        required_fields = REQUIRED_FIELDS_NODES

        missing_fields = [key for key in required_fields if key not in node_data or pd.isna(node_data[key])]
        if missing_fields:
            raise NodeReadingError(f"Missing fields in node {node_data.get('node_id')}: {missing_fields}")

    def _validate_line(self, line_data: dict):
        required_fields = REQUIRED_FIELDS_LINES

        missing_fields = [key for key in required_fields if key not in line_data or pd.isna(line_data[key])]
        if missing_fields:
            raise LineReadingError(f"Missing fields in line {line_data.get('line_id')}: {missing_fields}")

    def _validate_grid(self, grid_data: dict):
        required_fields = REQUIRED_FIELDS_GRID

        missing_fields = [key for key in required_fields if key not in grid_data or pd.isna(grid_data[key])]
        if missing_fields:
            raise GridReadingError(f"Missing fields in grid: {missing_fields}")

    def _validate_profile_length(self, profile):
        """Validate that the profile length matches the bidding time."""
        if len(profile) != self.bidding_time:
            log_and_print(f"Profile length {len(profile)} does not match bidding time {self.bidding_time}")
            raise ResourceReadingError(
                f"Profile length {len(profile)} does not match bidding time {self.bidding_time}"
            )
        elif True in np.isnan(profile):
            log_and_print(f"Profile contains NaN values: {profile}")
            raise ResourceReadingError(f"Profile contains NaN values: {profile}")

    def _validate_prices(self, prices: dict) -> None:
        """Validate price labels, lengths, NaNs, and consistency with bidding_time."""
        # Check required labels
        missing = [label for label in REQUIRED_LABELS_PRICES if label not in prices]
        if missing:
            log_and_print(f"Missing price labels in Excel: {missing}")
            raise PriceValidationError(f"Missing price labels in Excel: {missing}")

        # Check all lists have the same length
        lengths = {label: len(series) for label, series in prices.items()}
        unique_lengths = set(lengths.values())
        if len(unique_lengths) > 1:
            log_and_print(f"Inconsistent time series lengths in prices: {lengths}")
            raise PriceValidationError(f"Inconsistent time series lengths in prices: {lengths}")

        # Check length matches bidding_time if accessible
        expected_length = self.bidding_time  # Replace with self.bidding_time if available
        for label, series in prices.items():
            if len(series) != expected_length:
                log_and_print(f"Price series '{label}' has length {len(series)} but expected {expected_length}")
                raise PriceValidationError(f"Label '{label}' has length {len(series)} but expected {expected_length}")

        return None
