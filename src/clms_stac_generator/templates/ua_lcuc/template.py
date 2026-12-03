"""Configure the Urban Atlas land-cover and land-use change template.

Define filename recognition and static dataset values for the 2018-2021 change
product, including coverage, catalogue identifiers, legends, and WMS settings.
"""

import re
from importlib.resources import files

from ..template_model import OPTIONAL_DATE, UA_COMPONENT, UA_TAIL, Template

DATASET = "clms_ua_land-cover-land-use-change_europe_V010ha_3yearly_v1"

TEMPLATE = Template(
    pattern=re.compile(r"CLMS_UA_LCUC_C2018-2021_V010ha" + UA_TAIL + OPTIONAL_DATE),
    collection="clms_urban-atlas_land-cover-use-change_europe_V010ha_vector_static_v{version}",
    dataset=DATASET,
    product_type="urban_atlas",
    component=UA_COMPONENT,
    short_name="ua-lcuc",
    eodata_prefix=f"CLMS/land_cover_use_in_priority_areas/urban_atlas/{DATASET}/2021/01/01",
    wms_layer="UA_LCUC_2018-2021_VECTOR",
    legends=files(__package__).joinpath("legends"),
    year=2021,
    start_year=2018,
    sdi_id="copernicus_v_3035_10_k_uac-2018-2021_p_2018-2021_v01_r00",
    mmu=1000,
    mmu_label="0.10ha",
)
