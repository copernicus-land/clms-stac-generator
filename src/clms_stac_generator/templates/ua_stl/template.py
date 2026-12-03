"""Configure the Urban Atlas Street Tree Layer and its required Urban Mask.

Define filename recognition, static dataset metadata, legends, and WMS settings.
Mark the Urban Mask as required so both vectors are prepared and packaged.
"""

import re
from importlib.resources import files

from ..template_model import OPTIONAL_DATE, UA_COMPONENT, UA_TAIL, Template

DATASET = "clms_ua_street-tree-layer_europe_V005ha_3yearly_v1"

TEMPLATE = Template(
    pattern=re.compile(r"CLMS_UA_STL_S2021_V005ha" + UA_TAIL + OPTIONAL_DATE),
    collection="clms_urban-atlas_street-tree-layer_europe_V005ha_vector_static_v{version}",
    dataset=DATASET,
    product_type="urban_atlas",
    component=UA_COMPONENT,
    short_name="ua-stl",
    eodata_prefix=f"CLMS/land_cover_use_in_priority_areas/urban_atlas/{DATASET}/2021/01/01",
    wms_layer="UA_STL_2021_VECTOR",
    legends=files(__package__).joinpath("legends"),
    year=2021,
    start_year=2021,
    sdi_id="copernicus_v_3035_5_k_ua-stl-2021_p_2021_v01_r00",
    mmu=500,
    mmu_label="0.05ha",
    requires_mask=True,
)
