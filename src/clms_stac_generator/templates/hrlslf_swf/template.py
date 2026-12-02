import re
from importlib.resources import files

from ..model import OPTIONAL_DATE, Template

DATASET = "clms_slf_small-woody-features_europe_V002ha_3yearly_V1"

TEMPLATE = Template(
    pattern=re.compile(
        r"(?:CLMS_HRLSLF_)?SWF_S2021_VEC_(?P<cell>.+)_(?P<epsg>\d{4,5})"
        r"_V(?P<version>\d+)(?P<separator>[-_])R(?P<revision>\d+)" + OPTIONAL_DATE
    ),
    collection=DATASET,
    dataset=DATASET,
    product_type="small_woody_features",
    component="landcover_landuse",
    short_name="slf-swf",
    eodata_prefix=f"CLMS/landcover_landuse/small_woody_features/{DATASET}/2021/01/01",
    wms_layer=None,
    legends=files(__package__).joinpath("legends"),
    year=2021,
    sdi_id="copernicus_v_3035_5_k_swf-2021_p_2021-2022_v01_r00",
    mmu=200,
    mmu_label="0.02ha",
    mapping_width=30,
    legend_dir="legends",
)
