class OptimizationError(Exception):
    """
    Raised when the optimization model fails to converge.

    termination_condition / solver_status are the Pyomo TerminationCondition and
    SolverStatus of the failed solve, or None when the solver did not return results
    (e.g. solver not found, model could not be written).
    """

    def __init__(self, message: str, termination_condition=None, solver_status=None):
        super().__init__(message)
        self.termination_condition = termination_condition
        self.solver_status = solver_status

class PriceValidationError(Exception):
    """Raised when price data from Excel is invalid or malformed."""
    pass

class ResourceReadingError(Exception):
    """Raised when a resource cannot be correctly read."""
    pass

class ProfileLengthError(ResourceReadingError):
    """
    Raised when a time series (resource profile or price) does not have BIDDING_TIME steps.
    A ResourceReadingError, so the API returns it as a 422.
    """
    pass

class MissingDataError(ResourceReadingError):
    """
    Raised when a resource's time series or a price has no data for the target date, or its
    database load failed. A ResourceReadingError, so the API returns it as a 422.
    """
    pass

class NodeReadingError(Exception):
    """Raised when a node cannot be correctly read."""
    pass

class LineReadingError(Exception):
    """Raised when a line cannot be correctly read."""
    pass

class GridReadingError(Exception):
    """Raised when a grid cannot be correctly read."""
    pass

class TransformerReadingError(Exception):
    """Raised when a transformer cannot be correctly read."""
    pass

class ResourceInitializationError(Exception):
    """Raised when a resource cannot be correctly initialized."""
    pass

class DataLoadingError(Exception):
    """Raised when loading data files fails."""
    pass

class DatabaseLoadingError(DataLoadingError):
    """Raised when data that the optimization cannot run without fails to load from the database."""
    pass

class DatabaseConnectionError(DatabaseLoadingError):
    """
    Raised when no connection to the database can be opened (unreachable HOST, refused,
    timeout, wrong credentials). Every load would fail the same way, so build_inputs stops at
    the first one instead of trying every table. A DatabaseLoadingError, so the API returns 503.
    """
    pass
