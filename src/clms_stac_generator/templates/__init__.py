import re
from dataclasses import dataclass
from datetime import date
from uuid import NAMESPACE_URL, UUID, uuid5

from .hrlslf_swf.template import TEMPLATE as HRLSLF_SWF
from .hrlslf_swf_2015.template import TEMPLATE as HRLSLF_SWF_2015
from .model import Template
from .pa_lcu.template import TEMPLATE as PA_LCU
from .pa_lcu.template import canonical_delivery_name
from .ua_lcu.template import TEMPLATE_2018 as UA_LCU_2018
from .ua_lcu.template import TEMPLATE_2021 as UA_LCU_2021
from .ua_lcuc.template import TEMPLATE as UA_LCUC
from .ua_stl.template import TEMPLATE as UA_STL

PRODUCT_TYPES = {
    UA_LCU_2018.dataset: (UA_LCU_2018, UA_LCU_2021),
    UA_LCUC.dataset: (UA_LCUC,),
    UA_STL.dataset: (UA_STL,),
    PA_LCU.dataset: (PA_LCU,),
    HRLSLF_SWF.dataset: (HRLSLF_SWF_2015, HRLSLF_SWF),
}
TEMPLATES = tuple(
    template for variants in PRODUCT_TYPES.values() for template in variants
)

DATE_SUFFIX = re.compile(r"_\d{8}(?=(?:_[^/\\\s.]+)?(?:\.[^/\\]+)?$)")
REVISION = re.compile(r"(_V\d+)[-_]R(\d+)")


def normalize_name(name: str, with_dates: bool) -> str:
    if name.startswith("CLMS_PA-LCU_"):
        name = REVISION.sub(r"\1-R\2", name)
    return name if with_dates else DATE_SUFFIX.sub("", name)


@dataclass(frozen=True)
class Product:
    name: str
    uuid: UUID
    template: Template
    version: str
    product_version: str
    cell_id: str
    fua: str | None
    city: str | None
    country: str | None

    @property
    def collection(self) -> str:
        return self.template.collection.format(version=self.version.removeprefix("v"))


def detect_product(
    name: str, with_dates: bool = False, *, templates: tuple[Template, ...] = TEMPLATES
) -> Product | None:
    # Legacy XML filenames end in .gdb.xml; callers pass the .xml stem.
    if name.lower().endswith(".gdb"):
        name = name[:-4]
    name = canonical_delivery_name(name)
    for template in templates:
        match = template.pattern.fullmatch(name)
        if not match:
            continue

        fields = match.groupdict()
        if fields["date"]:
            date.fromisoformat(fields["date"])
        name = normalize_name(name, with_dates)
        logical_name = normalize_name(name, False)
        separator = "-" if template.short_name == "pa-lcu" else "_"
        fua, city = fields.get("fua"), fields.get("city")
        cell_id = fua or fields["cell"]
        country = fua[:2] if fua else None
        if template is HRLSLF_SWF_2015:
            cell_id = fields["cell"].upper()
            country = cell_id[:2]
            name = f"swf_2015_vec_{cell_id}_{fields['epsg']}_v{fields['version']}"
            logical_name = name
            if with_dates and fields["date"]:
                name += f"_{fields['date']}"
            cell_id = f"{cell_id}_{fields['epsg']}"
        if template is HRLSLF_SWF:
            if name.startswith("SWF_"):
                name = "CLMS_HRLSLF_" + name
            logical_name = REVISION.sub(r"\1_R\2", normalize_name(name, False))
            separator = fields["separator"]
            country = cell_id if len(cell_id) == 2 and cell_id.isalpha() else None
            cell_id = f"{cell_id}_{fields['epsg']}"

        version = f"v{fields['version']}"
        return Product(
            name,
            uuid5(NAMESPACE_URL, f"clms2stac:{logical_name}"),
            template,
            version,
            version
            if template is HRLSLF_SWF_2015
            else f"{version}{separator}r{fields['revision']}",
            cell_id,
            fua,
            city,
            "GB" if country == "UK" else country,
        )
    return None
