"""Define the shared data model and filename patterns for dataset templates.

Template stores the static dataset values used by product identification,
file preparation, legends, and JSON generation, including optional descriptions
and temporal coverage overrides.
"""

import re
from dataclasses import dataclass
from importlib.resources.abc import Traversable

UA_COMPONENT = "land_cover_use_in_priority_areas"
UA_TAIL = (
    r"_(?P<fua>[A-Z]{2}\d+L\d)_(?P<city>.+)_(?P<epsg>\d{4,5})"
    r"_V(?P<version>\d+)[_-]R(?P<revision>\d+)"
)
OPTIONAL_DATE = r"(?:_(?P<date>\d{8}))?"


@dataclass(frozen=True)
class Template:
    pattern: re.Pattern[str]
    collection: str
    dataset: str
    product_type: str
    component: str
    short_name: str
    eodata_prefix: str
    wms_layer: str | None
    legends: Traversable
    year: int
    sdi_id: str
    mmu: int
    mmu_label: str
    start_year: int | None = None
    mapping_width: int = 10
    legend_dir: str = "legend"
    requires_mask: bool = False
    end_year: int | None = None
    description: str | None = None
