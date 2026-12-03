# CLMS STAC Generator

## Input

`INPUT` is a local product directory or a parent directory whose immediate
subdirectories each contain one product from the selected dataset. Each product
needs a `.gpkg` or `.fgb` file and an XML metadata file. At least one filename
must contain the CLMS product name. STL also requires the Urban Mask vector.

## Setup and run

`uv sync` installs the CLI and its Python dependencies. Running the converter
requires Python 3.15, GDAL (`ogr2ogr`, `ogrinfo -json`, FlatGeobuf and spatial
SQLite support). Conversion runs offline. Linux x86_64 uses the bundled
`zipper_sums`. Windows and other platforms use the built-in Python implementation,
installed with the BLAKE3 dependency by `uv sync`. No separate executable is needed.
Set `ZIPPER_BIN=builtin` to select it explicitly on any platform, or set
`ZIPPER_BIN` to a compatible external executable to override it.

```sh
uv sync
uv run clms-stac-generator INPUT \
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
- **Small Woody Features (vector)** — `clms_slf_small-woody-features_europe_V002ha_3yearly_V1`

  - 2015 — `swf_2015_vec_BE053_3035_v012`
  - 2021 — `SWF_S2021_VEC_YT_32738_V01_R01`

Protected Areas deliveries named `CLMS_PA_LCUC_…` use the catalogue name
`CLMS_PA-LCU_…` in the output.

SWF can include a WMS preview link when its layer is set in
[`config.py`](src/clms_stac_generator/config.py).

### SWF 2015 legacy deliveries

The [2015 template](src/clms_stac_generator/templates/hrlslf_swf_2015/template.py)
accepts legacy vector names such as `swf_2015_vec_BE053_3035_v012.fgb` with
`swf_2015_vec_BE053_3035_v012.gdb.xml` metadata. It preserves the legacy product
name and full `v012` version label; it does not invent an `_R` revision suffix.
The country is `BE` and the cell identifier is `BE053_3035` in this example.

The reference year and target storage directory are 2015. The STAC/OData
coverage period is 2014–2016, using the
[EEA catalogue metadata](https://sdi.eea.europa.eu/catalogue/srv/api/records/afde0fbb-6401-45cd-aabd-3aa7b4b3a7f0).
The existing SWF dataset/collection identifier is reused for this year; generated
links describe the intended ingestion target and do not verify publication.
The bundled 2015 SLD distinguishes codes 1 (linear), 2 (patchy), and 3
(additional woody features). Legacy regional shapefile references in the XML
are updated to the packaged FGB filename and its format declaration.

Convert the geodatabase to `.fgb` or `.gpkg` first; the generator does not read
`.gdb` directories directly. Then run:

```powershell
uv run clms-stac-generator "testdata\swf_2015_vec_BE053_3035_v012" `
  --product-type clms_slf_small-woody-features_europe_V002ha_3yearly_V1 `
  --output-dir "out\swf_2015" `
  --workers 1
```

GDAL uses the PROJ database installed with `pyproj` to calculate the WGS84
footprint. A CRS authority missing from the vector is first resolved from its
full definition, then from the XML's ISO reference-system section if needed.
The XML fallback is accepted only when the datum, ellipsoid, projection method,
parameters and units agree with the vector. This supports legacy ESRI ETRS89
definitions without guessing from filenames or changing the input data.

## ZIP size and checksums

The built-in helper calculates ZIP byte size, MD5, and BLAKE3 without saving a ZIP
or loading entire data files into memory. It matches the bundled Linux helper's
stored-ZIP layout, product-directory prefix, file ordering, fixed origin timestamp,
UTF-8 headers, and data descriptors. It supports ZIP64 for large products. Windows
file permissions are represented as Unix regular files with mode `0644`, matching
the extracted product files used by the ingestion pipeline.

To calculate the values independently:

```powershell
uv run zipper_sums "path\to\product" "2026-12-02T10:11:13Z"
```

The output is one line: `<size_bytes> <md5> <blake3>`. An origin timestamp with a
timezone is required; it is converted to UTC and stored at ZIP's two-second
precision. The generator supplies this timestamp automatically.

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
