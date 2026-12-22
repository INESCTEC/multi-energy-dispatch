"""
Resource selection for POST /optimize.

The request body may restrict which rows of dso_resources_input_data go into the
optimization:

    selected = resource_ids ∪ (rows matching resource_types AND cel_ids)

- Values inside one filter are OR-ed; resource_types and cel_ids are AND-ed, and a
  filter that is left out does not restrict anything.
- If only resource_ids is given, the filter part is empty (not "all resources").
- An empty body {} selects every resource.

Filtering works on the raw rows returned by fetch_dso_resources_input_data (keys
"Resource_Id", "ResourceType", "Cel"), before the DataLoader validates them, so a
broken row that is not selected cannot fail the request.
"""
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, field_validator

from project import config


class SelectionError(ValueError):
    """The selection is invalid or selects nothing (mapped to HTTP 422)."""


class ResourceSelection(BaseModel):
    """Request body for POST /optimize. Every field is optional; {} means all resources."""

    model_config = ConfigDict(extra="forbid")

    resource_ids: Optional[list[StrictStr | StrictInt]] = Field(default=None, min_length=1)
    resource_types: Optional[list[StrictStr]] = Field(default=None, min_length=1)
    cel_ids: Optional[list[StrictStr | StrictInt]] = Field(default=None, min_length=1)

    @field_validator("resource_ids", "resource_types", "cel_ids")
    @classmethod
    def _no_blank_values(cls, values):
        if values is not None and any(_norm(v) == "" for v in values):
            raise ValueError("values must not be blank")
        return values

    def is_empty(self) -> bool:
        """No resource filter given (fields added by subclasses, such as "ev", do not count)."""
        return self.resource_ids is None and self.resource_types is None and self.cel_ids is None


def _norm(value) -> str:
    """Compare IDs and CELs as text: "1", 1 and a DB integer 1 all match."""
    return str(value).strip()


def select_resources(rows: list[dict], selection: ResourceSelection) -> list[dict]:
    """
    Return the rows chosen by `selection`, in table order and without duplicates.

    Raises SelectionError for unknown resource_ids / resource_types / cel_ids, and when
    the selection ends up empty.
    """
    ids = {_norm(v) for v in selection.resource_ids or []}
    types = {_norm(v) for v in selection.resource_types or []}
    cels = {_norm(v) for v in selection.cel_ids or []}

    # --- validation against the full table ---
    known_ids = {_norm(r.get("Resource_Id")) for r in rows}
    known_types = set(config.REQUIRED_FIELDS_BY_TYPE)
    known_cels = {_norm(r.get("Cel")) for r in rows if r.get("Cel") is not None}

    errors = []
    if ids - known_ids:
        errors.append(f"unknown resource_ids: {sorted(ids - known_ids)}")
    if types - known_types:
        errors.append(f"unknown resource_types: {sorted(types - known_types)} "
                      f"(valid: {sorted(known_types)})")
    if cels - known_cels:
        errors.append(f"unknown cel_ids: {sorted(cels - known_cels)}")
    if errors:
        raise SelectionError("; ".join(errors))

    # --- selection: resource_ids ∪ (resource_types ∧ cel_ids) ---
    has_filter = selection.resource_types is not None or selection.cel_ids is not None

    def matches_filter(row: dict) -> bool:
        return (has_filter
                and (selection.resource_types is None or row.get("ResourceType") in types)
                and (selection.cel_ids is None or _norm(row.get("Cel")) in cels))

    selected = [
        row for row in rows
        if selection.is_empty() or _norm(row.get("Resource_Id")) in ids or matches_filter(row)
    ]

    if not selected:
        raise SelectionError("selection matched no resources")
    return selected
