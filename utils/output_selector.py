"""
get:output_names module
=====================

Defines output based on the settings of config.py

Receiveis:
- system reserve participation (reserves market or none); powerflow, distribution and transmission configuration

Returns:
- output variable
"""
from project.config import OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST, OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_DEBUG, \
    OUTPUT_WITH_RESERVES_NO_POWERFLOW_DEBUG, OUTPUT_WITH_RESERVES_NO_POWERFLOW, OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST, \
    OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_DEBUG, \
    OUTPUT_NO_RESERVES_NO_POWERFLOW, OUTPUT_NO_RESERVES_NO_POWERFLOW_DEBUG, \
    OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_TRANS, OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_TRANS_DEBUG, \
    OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_TRANS_DEBUG, OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_TRANS, \
    OUTPUT_WITH_RESERVES_WITH_POWERFLOW_TRANS, OUTPUT_WITH_RESERVES_WITH_POWERFLOW_TRANS_DEBUG, \
    OUTPUT_NO_RESERVES_WITH_POWERFLOW_TRANS, OUTPUT_NO_RESERVES_WITH_POWERFLOW_TRANS_DEBUG, \
    OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_TRANS, OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_TRANS_DEBUG, \
    OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_TRANS, OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_TRANS_DEBUG, \
    OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST, OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_DEBUG, \
    OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST, OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_DEBUG, \
    OUTPUT_WITH_RESERVES_NO_POWERFLOW_TRANS, OUTPUT_WITH_RESERVES_NO_POWERFLOW_TRANS_DEBUG, \
    OUTPUT_NO_RESERVES_NO_POWERFLOW_TRANS, OUTPUT_NO_RESERVES_NO_POWERFLOW_TRANS_DEBUG


def get_output_names(*, system_reserves: bool, distribution: bool, transmission: bool, powerflow: bool):
    """
    Determine output file names based on system configuration.
    Returns:
        tuple[str, str]: (OUTPUT_NAME, OUTPUT_NAME_DEBUGGING)
    """
    # Combined T&D with powerflow
    if powerflow and distribution and transmission and system_reserves:
        return (
            OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_TRANS,
            OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_TRANS_DEBUG,
        )

    elif powerflow and distribution and transmission:
        return (
            OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_TRANS,
            OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_TRANS_DEBUG,
        )

    # Distribution only with powerflow
    elif powerflow and distribution and system_reserves:
        return (
            OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST,
            OUTPUT_WITH_RESERVES_WITH_POWERFLOW_DIST_DEBUG,
        )

    elif powerflow and distribution:
        return (
            OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST,
            OUTPUT_NO_RESERVES_WITH_POWERFLOW_DIST_DEBUG,
        )

    # Transmission only with powerflow
    elif powerflow and transmission and system_reserves:
        return (
            OUTPUT_WITH_RESERVES_WITH_POWERFLOW_TRANS,
            OUTPUT_WITH_RESERVES_WITH_POWERFLOW_TRANS_DEBUG,
        )

    elif powerflow and transmission:
        return (
            OUTPUT_NO_RESERVES_WITH_POWERFLOW_TRANS,
            OUTPUT_NO_RESERVES_WITH_POWERFLOW_TRANS_DEBUG,
        )

    # No powerflow — combined T&D
    elif not powerflow and distribution and transmission and system_reserves:
        return (
            OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_TRANS,
            OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_TRANS_DEBUG,
        )

    elif not powerflow and distribution and transmission:
        return (
            OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_TRANS,
            OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_TRANS_DEBUG,
        )

    # No powerflow — distribution only
    elif not powerflow and distribution and system_reserves:
        return (
            OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST,
            OUTPUT_WITH_RESERVES_NO_POWERFLOW_DIST_DEBUG,
        )

    elif not powerflow and distribution:
        return (
            OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST,
            OUTPUT_NO_RESERVES_NO_POWERFLOW_DIST_DEBUG,
        )

    # No powerflow — transmission only
    elif not powerflow and transmission and system_reserves:
        return (
            OUTPUT_WITH_RESERVES_NO_POWERFLOW_TRANS,
            OUTPUT_WITH_RESERVES_NO_POWERFLOW_TRANS_DEBUG,
        )

    elif not powerflow and transmission:
        return (
            OUTPUT_NO_RESERVES_NO_POWERFLOW_TRANS,
            OUTPUT_NO_RESERVES_NO_POWERFLOW_TRANS_DEBUG,
        )

    # No powerflow — no network
    elif system_reserves:
        return (
            OUTPUT_WITH_RESERVES_NO_POWERFLOW,
            OUTPUT_WITH_RESERVES_NO_POWERFLOW_DEBUG,
        )

    else:
        return (
            OUTPUT_NO_RESERVES_NO_POWERFLOW,
            OUTPUT_NO_RESERVES_NO_POWERFLOW_DEBUG,
        )