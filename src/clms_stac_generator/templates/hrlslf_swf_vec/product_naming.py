"""Normalize SWF delivery names into canonical CLMS product filenames.

Recognize legacy and canonical names for supported SWF years and standardize
cell, CRS, version, revision, and date fields for consistent package naming.
"""

import re

from ..template_model import OPTIONAL_DATE

CELL = r"(?:E\d{2}N\d{2}|[A-Z]{2}\d{3}|[A-Z]{2})"
MODERN = re.compile(
    r"(?:CLMS_HRLSLF_)?SWF_S(?P<year>2015|2018|2021)_VEC_"
    rf"(?P<cell>{CELL})(?:_(?:[A-Z]{{2}})(?:_[A-Z]{{2}})*)?"
    r"_(?P<epsg>\d{4,5})_V(?P<version>\d{1,2})[-_]R(?P<revision>\d{1,2})"
    + OPTIONAL_DATE,
    re.IGNORECASE,
)
LEGACY_2015 = re.compile(
    rf"SWF_(?P<year>2015)_VEC_(?P<cell>{CELL})_(?P<epsg>\d{{4,5}})"
    r"_V(?P<version>\d{2})(?P<revision>\d)" + OPTIONAL_DATE,
    re.IGNORECASE,
)
LEGACY_2018 = re.compile(
    rf"SWF_(?P<year>2018)_VEC_(?P<cell>{CELL})_(?P<epsg>\d{{4,5}})"
    r"_V(?P<version>\d{1,2})_(?P<revision>\d{1,2})" + OPTIONAL_DATE,
    re.IGNORECASE,
)


def canonical_swf_name(name: str) -> str:
    for pattern in (MODERN, LEGACY_2015, LEGACY_2018):
        match = pattern.fullmatch(name)
        if match is None:
            continue
        fields = match.groupdict()
        name = (
            f"CLMS_HRLSLF_SWF_S{fields['year']}_VEC_{fields['cell'].upper()}"
            f"_{int(fields['epsg']):05d}_V{int(fields['version']):02d}"
            f"_R{int(fields['revision']):02d}"
        )
        if fields["date"]:
            name += f"_{fields['date']}"
        return name
    return name


def canonical_pattern(year: int) -> re.Pattern[str]:
    return re.compile(
        rf"CLMS_HRLSLF_SWF_S{year}_VEC_(?P<cell>{CELL})_(?P<epsg>\d{{5}})"
        r"_V(?P<version>\d{2})_R(?P<revision>\d{2})" + OPTIONAL_DATE
    )
