"""Configure Urban Atlas land-cover and land-use templates for 2018 and 2021.

Define filename patterns, coverage, catalogue identifiers, legends, and WMS
layers used to identify products and build their output metadata.
"""

import re
from importlib.resources import files

from ..template_model import OPTIONAL_DATE, UA_COMPONENT, UA_TAIL, Template

DATASET = "clms_ua_land-cover-land-use_europe_V025ha_3yearly_v1"
EODATA_DATASET = f"CLMS/land_cover_use_in_priority_areas/urban_atlas/{DATASET}"

TEMPLATE_2018 = Template(
    pattern=re.compile(r"CLMS_UA_LCU_S2018_V025ha" + UA_TAIL + OPTIONAL_DATE),
    collection="clms_urban-atlas_land-cover-use_europe_V025ha_vector_static_v{version}",
    dataset=DATASET,
    product_type="urban_atlas",
    component=UA_COMPONENT,
    short_name="ua-lcu",
    eodata_prefix=f"{EODATA_DATASET}/2018/01/01",
    wms_layer="UA_LCU_2018_VECTOR",
    legends=files(__package__).joinpath("legends", "2018"),
    year=2018,
    start_year=2018,
    sdi_id="copernicus_v_3035_10_k_ua-2018_p_2018_v01_r00",
    mmu=2500,
    mmu_label="0.25ha",
)

TEMPLATE_2021 = Template(
    pattern=re.compile(r"CLMS_UA_LCU_S2021_V025ha" + UA_TAIL + OPTIONAL_DATE),
    collection="clms_urban-atlas_land-cover-use_europe_V025ha_vector_static_v{version}",
    dataset=DATASET,
    product_type="urban_atlas",
    component=UA_COMPONENT,
    short_name="ua-lcu",
    eodata_prefix=f"{EODATA_DATASET}/2021/01/01",
    wms_layer="UA_LCU_2021_VECTOR",
    legends=files(__package__).joinpath("legends", "2021"),
    year=2021,
    start_year=2021,
    sdi_id="copernicus_v_3035_10_k_ua-2021_p_2021_v01_r00",
    mmu=2500,
    mmu_label="0.25ha",
)
