"""Configure Protected Areas land-cover and land-use product metadata.

Define filename recognition, catalogue identifiers, coverage, legends, and WMS
settings. Normalize delivery filenames to the Protected Areas catalogue format.
"""

import re
from importlib.resources import files

from ..template_model import OPTIONAL_DATE, UA_COMPONENT, Template

DATASET = "clms_pa_land-cover-land-use_europe_V05ha_3yearly_v1"

DELIVERY_NAME = re.compile(
    r"^CLMS_PA_LCUC_S2021_(?P<cell>DU\d+)_[A-Z0-9]+_V05ha_EU27_"
    r"0?(?P<epsg>[1-9]\d{3,4})_V(?P<version>\d+)[_-]R(?P<revision>\d+)"
    r"(?P<suffix>_\d{8})?$"
)


def canonical_delivery_name(name: str) -> str:
    return DELIVERY_NAME.sub(
        r"CLMS_PA-LCU_S2021_V05ha_\g<cell>_\g<epsg>_V\g<version>-R\g<revision>\g<suffix>",
        name,
    )


TEMPLATE = Template(
    pattern=re.compile(
        r"CLMS_PA-LCU_S2021_V05ha_(?P<cell>DU\d+)_(?P<epsg>\d{4,5})"
        r"_V(?P<version>\d+)[_-]R(?P<revision>\d+)" + OPTIONAL_DATE
    ),
    collection="clms_protected-areas_land-cover-land-use_europe_V05ha_vector_static_v{version}",
    dataset=DATASET,
    product_type="protected_areas",
    component=UA_COMPONENT,
    short_name="pa-lcu",
    eodata_prefix=f"CLMS/land_cover_use_in_priority_areas/protected_areas/{DATASET}/2021/01/01",
    wms_layer="PA_LCU_2021_VECTOR",
    legends=files(__package__).joinpath("legends"),
    year=2021,
    sdi_id="copernicus_v_3035_10_k_pa-2021_p_2021_v01_r00",
    mmu=5000,
    mmu_label="0.5ha",
)
