# STAC CLMS Converter

## Input

`INPUT` is a local product directory or a parent directory whose immediate
subdirectories each contain one product from the selected dataset. Each product
needs a `.gpkg` or `.fgb` file and an XML metadata file. At least one filename
must contain the CLMS product name. STL also requires the Urban Mask vector.

## Setup and run

`uv sync` installs the CLI and its Python dependencies. Running the converter
requires Python 3.15, GDAL (`ogr2ogr`, `ogrinfo -json`, FlatGeobuf and spatial
SQLite support). Conversion runs offline. Linux x86_64 uses the bundled
`zipper_sums`. Other platforms can use `zipper_sums` on `PATH` or set `ZIPPER_BIN`.

```sh
uv sync
uv run stac-clms-converter INPUT \
  --product-type clms_ua_land-cover-land-use_europe_V025ha_3yearly_v1 \
  --output-dir out
```

`--product-type` takes a CDSE `DatasetIdentifier`. The defaults are `OUTPUT_DIR=out`
and `WORKERS=2`. Override them with `--output-dir` and `--workers`.

## Supported product types

- **Urban Atlas LCU** — `clms_ua_land-cover-land-use_europe_V025ha_3yearly_v1`

  - 2018 — `CLMS_UA_LCU_S2018_V025ha_UK029L1_NOTTINGHAM_03035_V01_R01_20250730`
  - 2021 — `CLMS_UA_LCU_S2021_V025ha_AL001L1_TIRANA_03035_V01_R01_20250620`

- **Urban Atlas LCUC** — `clms_ua_land-cover-land-use-change_europe_V010ha_3yearly_v1` — `CLMS_UA_LCUC_C2018-2021_V010ha_UK568L1_CHESHIRE_WEST_AND_CHESTER_03035_V01_R01_20250730`
- **Urban Atlas STL with Urban Mask** — `clms_ua_street-tree-layer_europe_V005ha_3yearly_v1` — `CLMS_UA_STL_S2021_V005ha_BE015L1_VERVIERS_03035_V01_R02_20251121`
- **Protected Areas LCU** — `clms_pa_land-cover-land-use_europe_V05ha_3yearly_v1` — `CLMS_PA_LCUC_S2021_DU0001_ALPALPS_V05ha_EU27_03035_V01_R01_20260227`
- **Small Woody Features (vector)** — `clms_slf_small-woody-features_europe_V002ha_3yearly_V1` — `SWF_S2021_VEC_YT_32738_V01_R01`

Protected Areas deliveries named `CLMS_PA_LCUC_…` use the catalogue name
`CLMS_PA-LCU_…` in the output.

SWF can include a WMS preview link when its layer is set in
[`config.py`](src/stac_clms_converter/config.py).

## Processing-date suffix

`WITH_DATES=false` is the default. Use `--with-dates` to keep the processing-date
suffix or `--no-with-dates` to remove it. The flags override `WITH_DATES`.

- `--no-with-dates` — `s3://eodata/CLMS/land_cover_use_in_priority_areas/urban_atlas/clms_ua_land-cover-land-use_europe_V025ha_3yearly_v1/2021/01/01/CLMS_UA_LCU_S2021_V025ha_AL001L1_TIRANA_03035_V01_R01/CLMS_UA_LCU_S2021_V025ha_AL001L1_TIRANA_03035_V01_R01.fgb`
- `--with-dates` — `s3://eodata/CLMS/land_cover_use_in_priority_areas/urban_atlas/clms_ua_land-cover-land-use_europe_V025ha_3yearly_v1/2021/01/01/CLMS_UA_LCU_S2021_V025ha_AL001L1_TIRANA_03035_V01_R01_20250620/CLMS_UA_LCU_S2021_V025ha_AL001L1_TIRANA_03035_V01_R01_20250620.fgb`

## Output

Each TAR contains STAC and OData JSON, FlatGeobuf data, XML, companion files and
legend styles. Each successful product emits a JSON line with the TAR path,
`product-uuid`, `s3_path` from OData `S3Path`, `s3_path_without_dates`, creation
time, size and MD5. A failed product gives the batch a nonzero exit status.

Save stdout to `products.ndjson` to build a product path-to-UUID map.

```sh
jq -s 'map({key: .s3_path_without_dates, value: ."product-uuid"}) | from_entries' products.ndjson
```
