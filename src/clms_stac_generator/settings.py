"""Define runtime settings, service URLs, and shared CDSE identifiers.

Load defaults and environment variables for output paths, worker count, legends,
CSV reporting, and ZIP checksum calculation. Command-line values override these
settings when the package generator starts.
"""

import platform
import sys
from pathlib import Path
from uuid import UUID

from pydantic import PositiveInt
from pydantic_settings import BaseSettings, SettingsConfigDict

BRAND_ID = UUID("d1824fef-8cf8-2125-3788-e75e9075bfe3")
CDSE_WMS_URL = "https://mapserver.dataspace.copernicus.eu/ogc"
SWF_WMS_URL = CDSE_WMS_URL
# Optional name of the published SWF vector layer.
SWF_WMS_LAYER: str | None = None

DEFAULT_ZIPPER_BIN = (
    str(Path(__file__).with_name("bin") / "zipper_sums-linux-x86_64")
    if sys.platform == "linux" and platform.machine() == "x86_64"
    else "builtin"
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    output_dir: Path = Path("out")
    legend_folder: Path | None = None
    report_csv: Path | None = None
    json_output: bool = False
    with_dates: bool = False
    zipper_bin: str = DEFAULT_ZIPPER_BIN
    workers: PositiveInt = 2
