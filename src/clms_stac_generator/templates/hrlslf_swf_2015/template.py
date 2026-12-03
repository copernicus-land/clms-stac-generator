import re
from importlib.resources import files

from ..hrlslf_swf.template import DATASET
from ..model import OPTIONAL_DATE, Template

# Catalogue metadata and class definitions:
# https://sdi.eea.europa.eu/catalogue/srv/api/records/afde0fbb-6401-45cd-aabd-3aa7b4b3a7f0
TEMPLATE = Template(
    pattern=re.compile(
        r"swf_2015_vec_(?P<cell>[A-Z]{2}(?:\d{3})?)_(?P<epsg>\d{4,5})"
        r"_v(?P<version>\d{3})" + OPTIONAL_DATE,
        re.IGNORECASE,
    ),
    collection=DATASET,
    dataset=DATASET,
    product_type="small_woody_features",
    component="landcover_landuse",
    short_name="slf-swf",
    eodata_prefix=f"CLMS/landcover_landuse/small_woody_features/{DATASET}/2015/01/01",
    wms_layer=None,
    legends=files(__package__).joinpath("legends"),
    year=2015,
    start_year=2014,
    end_year=2016,
    sdi_id="copernicus_v_3035_5_k_swf-2015_p_2014-2016_v01_r00",
    mmu=200,
    mmu_label="0.02ha",
    mapping_width=30,
    legend_dir="legends",
)


def legacy_layer_name(name: str) -> str:
    """Name used by the original regional shapefile in legacy delivery XML."""
    match = TEMPLATE.pattern.fullmatch(name)
    if match is None:
        raise ValueError(f"Not a SWF 2015 product: {name}")
    cell, epsg = match["cell"].upper(), match["epsg"]
    region = f"_{cell[2:]}" if cell[2:] else ""
    return f"swf_2015_vec_{cell[:2]}_{epsg}{region}_full"
