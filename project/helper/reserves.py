"""
Check for the reserve settings in config.py (RATIO_UPWARD_DOWNWARD_RESERVE), shared by the Excel
run (project/main.py) and the API (services/app.py), which can also override it per request.
"""
import math


def validate_reserves_config(ratio) -> None:
    """
    Raise ValueError if the ratio is not None (no relation between upward and downward reserve)
    or a finite number > 0. Checked whatever SYSTEM_RESERVES_PARTICIPATION is, so an invalid
    config value fails at start.
    """
    if ratio is None:
        return
    if isinstance(ratio, bool) or not isinstance(ratio, (int, float)) or not math.isfinite(ratio) or ratio <= 0:
        raise ValueError(f"Invalid RATIO_UPWARD_DOWNWARD_RESERVE {ratio!r}: use a number > 0, "
                         f"or None for no relation between upward and downward reserve")
