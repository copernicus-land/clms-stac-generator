"""Configure the shared SWF vector template for 2015, 2018, and 2021.

Keep year-specific coverage dates, descriptions, SDI identifiers, and legend
folders in YEAR_SETTINGS. Build the templates used to recognize products and
populate their STAC and OData metadata.
"""

from importlib.resources import files

from ..template_model import Template
from .product_naming import canonical_pattern, canonical_swf_name

DATASET = "clms_slf_small-woody-features_europe_V002ha_3yearly_v1"

# These are the only year-specific values. The naming, dataset and other
# product attributes are shared by every SWF vector delivery.
YEAR_SETTINGS = {
    # https://sdi.eea.europa.eu/catalogue/srv/api/records/afde0fbb-6401-45cd-aabd-3aa7b4b3a7f0
    2015: {
        "start_year": 2014,
        "end_year": 2016,
        "sdi_id": "copernicus_v_3035_5_k_swf-2015_p_2014-2016_v01_r00",
        "description": "High Resolution land cover characteristics for the 2015 reference year. Small woody landscape features are important vectors of biodiversity and provide information on fragmentation of habitats with a direct potential for restoration while also providing a link to hazard protection and green infrastructure, amongst others. VHR_IMAGE_2015 made available in the ESA Copernicus DWH will be the main data source for the detection of small woody features identifiable within the given image resolution. The Small Woody Features (SWFs) layer contains woody linear and patchy elements but will not be further differentiated into trees, hedges, bushes and scrub. The spatial pattern shall be limited to linear structures and isolated patches on the basis of geometric characteristics.",
        "legend_folder": "2015",
    },
    # https://sdi.eea.europa.eu/catalogue/srv/api/records/7fd9d32e-8c2f-42b2-b959-c8e12b843821
    2018: {
        "start_year": 2017,
        "end_year": 2019,
        "sdi_id": "copernicus_v_3035_5_k_swf-2018_p_2017-2019_v01_r00",
        "description": "High Resolution land cover characteristics for the 2018 reference year. Small woody landscape features are important vectors of biodiversity and provide information on fragmentation of habitats with a direct potential for restoration while also providing a link to hazard protection and green infrastructure, amongst others. VHR_IMAGE_2018 made available in the ESA Copernicus DWH will be the main data source for the detection of small woody features identifiable within the given image resolution. The Small Woody Features (SWFs) layer contains woody linear and patchy elements but will not be further differentiated into trees, hedges, bushes and scrub. The spatial pattern shall be limited to linear structures and isolated patches on the basis of geometric characteristics.",
        "legend_folder": "2018-2021",
    },
    #https://sdi.eea.europa.eu/catalogue/srv/api/records/b4ca42b1-35f5-4682-9792-b6b113edf95c
    2021: {
        "start_year": 2020,
        "end_year": 2022,
        "sdi_id": "copernicus_v_3035_5_k_swf-2021_p_2021-2022_v01_r00",
        "description": "High Resolution land cover characteristics for the 2021 reference year. Small woody landscape features are important vectors of biodiversity and provide information on fragmentation of habitats with a direct potential for restoration while also providing a link to hazard protection and green infrastructure, amongst others. VHR_IMAGE_2021 made available in the ESA Copernicus DWH will be the main data source for the detection of small woody features identifiable within the given image resolution. The Small Woody Features (SWFs) layer contains woody linear and patchy elements but will not be further differentiated into trees, hedges, bushes and scrub. The spatial pattern shall be limited to linear structures and isolated patches on the basis of geometric characteristics.",
        "legend_folder": "2018-2021",
    },
}


def make_template(year: int) -> Template:
    settings = YEAR_SETTINGS[year]
    return Template(
        pattern=canonical_pattern(year),
        collection=DATASET,
        dataset=DATASET,
        product_type="small_woody_features",
        component="landcover_landuse",
        short_name="slf-swf",
        eodata_prefix=f"CLMS/landcover_landuse/small_woody_features/{DATASET}/{year}/01/01",
        wms_layer=None,
        legends=files(__package__).joinpath("legends", settings["legend_folder"]),
        year=year,
        start_year=settings["start_year"],
        end_year=settings["end_year"],
        sdi_id=settings["sdi_id"],
        mmu=200,
        mmu_label="0.02ha",
        mapping_width=30,
        legend_dir="legends",
        description=settings["description"]

    )


TEMPLATES_BY_YEAR = {year: make_template(year) for year in YEAR_SETTINGS}


def legacy_layer_name(name: str) -> str:
    """Name used by the original regional shapefile in 2015 delivery XML."""
    match = canonical_pattern(2015).fullmatch(canonical_swf_name(name))
    if match is None:
        raise ValueError(f"Not a SWF 2015 product: {name}")
    cell, epsg = match["cell"].upper(), str(int(match["epsg"]))
    region = f"_{cell[2:]}" if cell[2:] else ""
    return f"swf_2015_vec_{cell[:2]}_{epsg}{region}_full"
