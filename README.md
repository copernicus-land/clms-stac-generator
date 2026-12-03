# CLMS STAC Generator

## Python file guide

Application files are in `src/clms_stac_generator/`. Each Python file starts
with a description of its purpose.

| File | Purpose |
| --- | --- |
| `package_generator.py` (previously `cli.py`) | Read command-line arguments, run the conversion batch, and create TAR packages. |
| `json_builder.py` (previously `metadata.py`) | Build STAC and OData JSON, assets, links, and ZIP checksum metadata. |
| `product_preparation.py` (previously `product_tree.py`) | Discover inputs, stage vectors and XML, apply filenames, and copy legends. |
| `vector_processing.py` (previously `vector.py`) | Inspect and convert vectors, resolve CRS, and calculate geometry and bounding boxes. |
| `progress_reporter.py` (previously `reporting.py`) | Show progress and ETA, and save detailed CSV results and failure reasons. |
| `settings.py` (previously `config.py`) | Define defaults, environment settings, service URLs, and shared identifiers. |
| `async_tasks.py` (previously `async_io.py`) | Run file operations and external commands with cancellation handling. |
| `wms_links.py` (previously `wms.py`) | Build optional WMS preview links for STAC. |
| `zipper_sums.py` | Calculate ZIP size, MD5, and BLAKE3 without saving a ZIP. |
| `templates/__init__.py` | Register templates, identify products, and assign stable UUIDs. |
| `templates/template_model.py` (previously `model.py`) | Define the shared dataset template fields, including description. |
| `templates/<dataset>/template.py` | Define static metadata, filename patterns, coverage, and legends for a dataset. |
| `templates/hrlslf_swf_vec/product_naming.py` (previously `naming.py`) | Normalize legacy SWF filenames to canonical CLMS product names. |
| `__init__.py` files | Define Python packages and describe their contents. |

The command remains `uv run clms-stac-generator ...`. After updating this
checkout, run `uv sync` to refresh its installed command entry point.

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

## Package data, XML, custom legends and JSON in one run

Use `--legend-folder` to select a folder containing your product's `.qml`, `.sld`
and `.lyrx` files. All matching files immediately inside that folder are copied
with their original filenames; unrelated files and subfolders are not included.
The selected files replace the bundled styles. Without this option, the bundled
styles are used. The environment variable `LEGEND_FOLDER` can also supply the path.
For a mixed-year batch, this can instead be a root folder with `2015/`, `2018/`
and `2021/` subfolders, each holding that year's styles. The matching year is
selected automatically. A flat folder still applies the same styles to all products.

For example, after replacing the legend path with your actual folder:

```powershell
uv run clms-stac-generator "testdata\swf_2015_vec_BE053_3035_v012" `
  --product-type clms_slf_small-woody-features_europe_V002ha_3yearly_V1 `
  --legend-folder "D:\path\to\swf-2015-legends" `
  --output-dir "out\swf_2015_custom"
```

This generates one TAR per product, including newly generated STAC and OData JSON:

```text
<product>.tar
├── <product>_stac.json
├── <product>_odata.json
└── <product>/
    ├── <product>.fgb
    ├── <product>.xml
    └── legends/
        ├── <style>.qml
        ├── <style>.sld
        └── <style>.lyrx
```

The legend-directory name follows the dataset template (`legends` for SWF,
`legend` for the other currently supported datasets). Legend assets, file sizes,
checksums and ZIP metadata are calculated after the selected files are copied.
A missing folder or one without supported style files is rejected before data
conversion. If a year-folder root is supplied, every year in the batch must have
styles in its corresponding subfolder (or fallback styles in the root).

## Supported product types

- **Urban Atlas LCU** — `clms_ua_land-cover-land-use_europe_V025ha_3yearly_v1`

  - 2018 — `CLMS_UA_LCU_S2018_V025ha_UK029L1_NOTTINGHAM_03035_V01_R01_20250730`
  - 2021 — `CLMS_UA_LCU_S2021_V025ha_AL001L1_TIRANA_03035_V01_R01_20250620`

- **Urban Atlas LCUC** — `clms_ua_land-cover-land-use-change_europe_V010ha_3yearly_v1` — `CLMS_UA_LCUC_C2018-2021_V010ha_UK568L1_CHESHIRE_WEST_AND_CHESTER_03035_V01_R01_20250730`
- **Urban Atlas STL with Urban Mask** — `clms_ua_street-tree-layer_europe_V005ha_3yearly_v1` — `CLMS_UA_STL_S2021_V005ha_BE015L1_VERVIERS_03035_V01_R02_20251121`
- **Protected Areas LCU** — `clms_pa_land-cover-land-use_europe_V05ha_3yearly_v1` — `CLMS_PA_LCUC_S2021_DU0001_ALPALPS_V05ha_EU27_03035_V01_R01_20260227`
- **Small Woody Features (vector)** — `clms_slf_small-woody-features_europe_V002ha_3yearly_V1`

  - 2015 — `swf_2015_vec_BE053_3035_v012`
  - 2018 — `SWF_2018_VEC_E10N27_03035_V1_0`
  - 2021 — `SWF_S2021_VEC_YT_32738_V01_R01`

Protected Areas deliveries named `CLMS_PA_LCUC_…` use the catalogue name
`CLMS_PA-LCU_…` in the output.

SWF can include a WMS preview link when its layer is set in
[`settings.py`](src/clms_stac_generator/settings.py).

### SWF 2015, 2018 and 2021 in one batch

One SWF `--product-type` handles all three supported years. The year, cell,
version and revision are read from each product's filenames. Both legacy names
and canonical `CLMS_HRLSLF_...` names are accepted. Input files are preserved;
the generated package uses the following names consistently:

| Input product name | Generated product name |
| --- | --- |
| `swf_2015_vec_AL065_3035_v012` | `CLMS_HRLSLF_SWF_S2015_VEC_AL065_03035_V01_R02` |
| `SWF_2018_VEC_E10N27_03035_V1_0` | `CLMS_HRLSLF_SWF_S2018_VEC_E10N27_03035_V01_R00` |
| `SWF_S2021_VEC_E12N22_03035_V01_R01` | `CLMS_HRLSLF_SWF_S2021_VEC_E12N22_03035_V01_R01` |

The name is used for the product directory, `.fgb`, `.xml`, `.tar`, STAC/OData
JSON filenames, product identifiers and asset/storage paths. Recognised legacy
file references and product-name strings inside XML are updated too. ISO metadata
UUIDs and general dataset titles remain unchanged. EPSG codes are padded to five
digits, versions/revisions to two. The 2015 `v012` suffix maps to `V01_R02`;
2018 `V1_0` maps to `V01_R00`. Optional country suffixes on 2021 grid deliveries
are omitted from the canonical name. Legacy `.gdb.xml` metadata is accepted.

Product UUIDs are derived from the canonical name without its processing date.
Legacy and canonical aliases now give the same UUID. Previously generated 2015
UUIDs based on the old lowercase name will therefore change when regenerated.

For 2015, the reference year and target storage directory are 2015. The STAC/OData
coverage period is 2014–2016, using the
[EEA catalogue metadata](https://sdi.eea.europa.eu/catalogue/srv/api/records/afde0fbb-6401-45cd-aabd-3aa7b4b3a7f0).
The existing SWF dataset/collection identifier is reused for this year; generated
links describe the intended ingestion target and do not verify publication.
The bundled 2015 SLD distinguishes codes 1 (linear), 2 (patchy), and 3
(additional woody features). Legacy regional shapefile references in the XML
are updated to the packaged FGB filename and its format declaration.
The [shared SWF vector template](src/clms_stac_generator/templates/hrlslf_swf_vec/template.py)
contains common settings and a `YEAR_SETTINGS` table for 2015, 2018 and 2021.
There are no separate per-year Python template packages. Its 2018 configuration
uses reference year 2018 and coverage 2017–2019, following its
[EEA catalogue record](https://sdi.eea.europa.eu/catalogue/srv/api/records/7fd9d32e-8c2f-42b2-b959-c8e12b843821).
Its bundled single-class style is shared with the 2021 template.

Convert the geodatabase to `.fgb` or `.gpkg` first; the generator does not read
`.gdb` directories directly. Then run:

```powershell
uv run clms-stac-generator "testdata\input" `
  --product-type clms_slf_small-woody-features_europe_V002ha_3yearly_V1 `
  --output-dir "testdata\output\swf_all_years" `
  --workers 2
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
legend styles. By default the terminal shows one compact result line per product:

```text
1/5 IN:swf_2015_vec_BA072_3035_v012 OUT:CLMS_HRLSLF_SWF_S2015_VEC_BA072_03035_V01_R02.tar STATUS:OK ETA:1hr
2/5 IN:bad-product OUT:- STATUS:FAILED ETA:55min REASON:No FGB, GPKG or XML filename matches ...
```

An interactive terminal also refreshes one `STATUS:RUNNING` line while work is
in progress. Redirected output contains complete lines without carriage-return
updates. With multiple workers, result lines appear in completion order; the CSV
also records the original input index. ETA refers to the remaining batch, uses
observed input-byte throughput, and shows `calculating` until a product succeeds.
It is an estimate and can change when products differ in complexity.

Every run automatically writes an Excel-readable UTF-8 CSV under the output
directory, named `conversion_report_<UTC timestamp>.csv`. Override its location:

```powershell
uv run clms-stac-generator "testdata\input" `
  --product-type clms_slf_small-woody-features_europe_V002ha_3yearly_v1 `
  --output-dir "testdata\output\swf_all_years" `
  --report-csv "testdata\output\swf_all_years\details.csv"
```

The CSV includes every selected product, including failures during identification:
input/output names and paths, status, dataset and year, UTC start/end times,
duration, input file count and bytes, TAR size and MD5, product UUID, target S3
paths, error type, and the full failure reason. Rows are flushed as products finish.
Interrupted products are recorded as `CANCELLED`. Existing CSV reports are never
overwritten; choose a fresh path for a new run. `REPORT_CSV` can set the path too.
The final terminal line gives totals and the CSV path. A failed product gives the
batch a nonzero exit status; other products continue processing.

For the previous machine-readable output, use `--json` (`JSON_OUTPUT=true` also
works). Successful products emit NDJSON on stdout, and readable progress goes to
stderr. Each record contains the TAR path, `product-uuid`, `s3_path` from OData
`S3Path`, `s3_path_without_dates`, creation time, size and MD5.

Save that stdout to `products.ndjson` to build a product path-to-UUID map:

```sh
uv run clms-stac-generator INPUT --product-type DATASET_IDENTIFIER --json > products.ndjson
jq -s 'map({key: .s3_path_without_dates, value: ."product-uuid"}) | from_entries' products.ndjson
```
