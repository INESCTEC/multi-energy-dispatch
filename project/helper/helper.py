"""
Logging utility module.

This sets up a singleton logger named "MyLogger" that:
- Outputs logs both to the terminal and to a file ("logs.log").
- Prevents multiple handler attachments (safe for reuse across modules).
- Takes its level from the LOG_LEVEL environment variable (DEBUG, INFO, WARNING, ERROR;
  default INFO). Full dumps (datafev response, JSON inputs) are only logged at DEBUG.
- Provides a simple `log_and_print()` function to log messages at INFO level.

Usage:
    from helper.helper import log_and_print, logger
    log_and_print("This will appear in the console and in logs.log")
    logger.warning("So will this, also with LOG_LEVEL=WARNING")
"""
import logging
import os
import sys

DEFAULT_LOG_LEVEL = "INFO"


def log_level_from_env() -> tuple[int, str | None]:
    """
    The level named by LOG_LEVEL (case-insensitive) and None, or INFO and the invalid value
    when LOG_LEVEL is not a known level name.
    """
    name = os.getenv("LOG_LEVEL", DEFAULT_LOG_LEVEL).strip().upper() or DEFAULT_LOG_LEVEL
    level = logging.getLevelName(name)  # an int for a known name, else the string "Level <name>"
    if isinstance(level, int):
        return level, None
    return logging.INFO, name


class ConsoleFormatter(logging.Formatter):
    """
    Console lines: INFO and DEBUG as just the message, WARNING and above as "<LEVEL>: message".
    The label comes only from here: messages do not start with their level name.
    """

    def __init__(self):
        super().__init__('%(message)s')

    def format(self, record: logging.LogRecord) -> str:
        message = super().format(record)
        if record.levelno >= logging.WARNING:
            message = f"{record.levelname}: {message}"
        return message


# Setup logger only once
logger = logging.getLogger("MyLogger")

# Prevent multiple handlers if script is imported or run multiple times
if not logger.handlers:
    # File handler (logs saved to file)
    file_handler = logging.FileHandler("logs.log")
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))

    # Console handler (logs shown in terminal)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(ConsoleFormatter())

    # Add both handlers to the logger
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)


def apply_log_level():
    """
    Set the logger's level from LOG_LEVEL. Called on import, and again by the app after
    load_dotenv(), so a LOG_LEVEL given in .env is used too.
    """
    level, invalid = log_level_from_env()
    logger.setLevel(level)
    if invalid is not None:
        logger.warning(f"LOG_LEVEL={invalid!r} is not a log level: INFO used.")


apply_log_level()


def log_and_print(message: str):
    """Logs the message to both console and file."""
    logger.info(message)
