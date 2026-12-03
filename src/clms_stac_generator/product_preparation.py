"""Prepare the product folder that will be included in the output TAR.

Discover and identify inputs, copy or convert vectors to FlatGeobuf, apply
canonical filenames, update XML references, and copy the selected legend files.
Work on staged copies so the original delivery is preserved.
"""

import os
import re
import shutil
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from urllib.parse import quote

from .async_tasks import run_file_work
from .templates import PRODUCT_TYPES, Product, detect_product, normalize_name
from .templates.hrlslf_swf_vec.template import legacy_layer_name
from .vector_processing import conversion_layers, convert_layer, is_urban_mask

STYLE_SUFFIXES = {".sld", ".qml", ".lyrx"}
VECTOR_SUFFIXES = {".fgb", ".gpkg"}
FORMAT_NAMES = {
    "geopackage", "gpkg", "shp", "shapefile", "esri shapefile",
    "gdb", "file geodatabase", "esri file geodatabase",
}
DATED_REFERENCE = re.compile(
    r"(?<![\w.-])[\w.-]+_\d{8}(?:_[\w-]+)?\.(?:fgb|gpkg|xml)(?![\w.-])",
    re.IGNORECASE,
)


def same_product(stem: str, product: Product) -> bool:
    match = detect_product(stem)
    return match is not None and match.uuid == product.uuid


def source_files(source: Path, output_dir: Path) -> list[Path]:
    wrapper = source / source.name
    paths = []
    for directory, subdirs, filenames in source.walk():
        subdirs[:] = sorted(name for name in subdirs if directory / name != output_dir)
        for path in [
            *(directory / name for name in subdirs),
            *(directory / name for name in filenames),
        ]:
            if path.is_symlink():
                raise ValueError(
                    f"Symbolic link in product: {path.relative_to(source)}"
                )

        for name in sorted(filenames):
            path = directory / name
            relative = path.relative_to(
                wrapper if path.is_relative_to(wrapper) else source
            )
            if path.suffix.lower() in STYLE_SUFFIXES and relative.parts[0] in {
                "legend",
                "legends",
            }:
                continue
            if not path.is_file():
                raise ValueError(f"Expected a regular file: {path.relative_to(source)}")
            paths.append(path)
    return paths


def identify_product(
    inputs: list[Path], product_type: str, with_dates: bool
) -> Product:
    templates = PRODUCT_TYPES[product_type]
    candidates: list[tuple[Path, Product]] = []
    for path in inputs:
        if path.suffix.lower() in VECTOR_SUFFIXES | {".xml"}:
            match = detect_product(path.stem, with_dates, templates=templates)
            if match is not None:
                candidates.append((path, match))
    if not candidates:
        raise ValueError(
            f"No FGB, GPKG or XML filename matches --product-type {product_type}"
        )
    if len({product.uuid for _, product in candidates}) > 1:
        raise ValueError("Multiple product names found in the same directory")
    # When requested, use a delivery date supplied by the product files.
    _, product = min(
        candidates,
        key=lambda candidate: (
            with_dates
            and candidate[1].name == normalize_name(candidate[1].name, False),
            candidate[0].suffix.lower() == ".xml",
        ),
    )
    return product


def destination_path(
    path: Path, source: Path, product: Product, with_dates: bool
) -> Path:
    wrapper = source / source.name
    base = wrapper if path.is_relative_to(wrapper) else source
    relative = path.relative_to(base)
    suffix = path.suffix.lower()
    name = normalize_name(path.name, with_dates)
    if suffix in VECTOR_SUFFIXES | {".xml"}:
        if product.template.requires_mask and is_urban_mask(path.stem):
            mask_suffix = ".fgb" if suffix == ".gpkg" else suffix
            return Path(product.name.replace("_STL_", "_UM_", 1) + mask_suffix)
        name = Path(name).with_suffix(suffix).name
    if suffix == ".gpkg":
        name = Path(name).with_suffix(".fgb").name
    parents = tuple(normalize_name(part, with_dates) for part in relative.parts[:-1])
    if suffix == ".xml" and len(parents) == 1 and parents[0] == "metadata":
        parents = ()
    return Path(*parents, name)


def primary_file(
    candidates: list[Path], preferred: str, product: Product, label: str
) -> Path:
    if not candidates:
        raise ValueError(f"Missing required {label}")
    exact = [path for path in candidates if path.stem == preferred]
    if len(exact) == 1:
        return exact[0]
    matching = [path for path in candidates if same_product(path.stem, product)]
    if len(matching) == 1:
        return matching[0]
    if len(candidates) == 1:
        return candidates[0]
    raise ValueError(f"Ambiguous {label}: {', '.join(map(str, candidates))}")


def external_legend_files(folder: Path, year: int | None = None) -> list[Path]:
    if folder.is_symlink():
        raise ValueError(f"Symbolic link in legend folder: {folder}")
    if not folder.is_dir():
        raise ValueError(f"Legend folder does not exist: {folder}")
    if year is not None and (folder / str(year)).exists():
        return external_legend_files(folder / str(year))
    paths = sorted(path for path in folder.iterdir() if path.suffix.lower() in STYLE_SUFFIXES)
    if not paths and year is None:
        year_folders = [folder / str(value) for value in (2015, 2018, 2021) if (folder / str(value)).exists()]
        if year_folders:
            return [path for child in year_folders for path in external_legend_files(child)]
    if not paths:
        label = f" for year {year}" if year is not None else ""
        raise ValueError(f"No .qml, .sld or .lyrx legend files{label} in {folder}")
    for path in paths:
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Expected a regular legend file: {path}")
    return paths


def copy_legends(target: Path, product: Product, legend_folder: Path | None = None) -> None:
    template = product.template
    if legend_folder is not None:
        resources = external_legend_files(legend_folder, template.year)
        folder = target / template.legend_dir
        folder.mkdir(exist_ok=True)
        for resource in resources:
            shutil.copy2(resource, folder / resource.name)
        return
    resources = sorted(template.legends.iterdir(), key=lambda path: path.name)
    if not resources:
        raise ValueError(
            f"Missing bundled legends for {template.short_name} {template.year}"
        )
    folder = target / template.legend_dir
    folder.mkdir(exist_ok=True)
    for resource in resources:
        (folder / resource.name).write_bytes(resource.read_bytes())


def references(
    source: Path,
    xml: Path,
    xml_target: Path,
    paths: dict[Path, Path],
    with_dates: bool,
    product: Product,
) -> dict[str, str]:
    wrapper = source / source.name
    counts = Counter(path.name for path in paths)
    replacements: dict[str, str] = {}
    for original, final in paths.items():
        old_relative = original.relative_to(source)
        old_from_xml = Path(os.path.relpath(original, xml.parent)).as_posix()
        new_from_xml = Path(os.path.relpath(final, xml_target.parent)).as_posix()
        aliases = {
            old_relative.as_posix(): final.as_posix(),
            old_from_xml: new_from_xml,
            f"./{old_from_xml}": new_from_xml,
        }
        if original.is_relative_to(wrapper):
            aliases[original.relative_to(wrapper).as_posix()] = final.as_posix()
        if counts[original.name] == 1:
            aliases[original.name] = new_from_xml
            aliases[normalize_name(original.name, False)] = new_from_xml
            aliases[normalize_name(original.name, with_dates)] = new_from_xml
        if final.suffix == ".fgb":
            for old, updated in list(aliases.items()):
                aliases[old[: -len(original.suffix)] + ".gpkg"] = updated
                aliases[old[: -len(original.suffix)] + ".GPKG"] = updated
                aliases[old[: -len(original.suffix)] + ".fgb"] = updated
            if product.template.short_name == "slf-swf" and product.template.year == 2015 and final.stem == product.name:
                for stem in (original.stem, legacy_layer_name(product.name)):
                    for extension in (".shp", ".gdb"):
                        aliases[stem + extension] = new_from_xml
            if product.template.short_name == "slf-swf" and product.template.year == 2018 and final.stem == product.name:
                match = product.template.pattern.fullmatch(product.name)
                assert match is not None
                for epsg in {match["epsg"], str(int(match["epsg"]))}:
                    aliases[f"{match['cell']}_SWF_2018_VEC_eu_{epsg}.gdb"] = new_from_xml
        if counts[original.name] == 1 and product.template.short_name == "slf-swf":
            # Update product identifiers as well as file references. Leave
            # unrelated ISO metadata UUIDs and dataset titles unchanged.
            original_name = original.stem.removesuffix(".gdb")
            if same_product(original_name, product):
                aliases[original_name] = product.name
        replacements.update(aliases)
    replacements.update(
        (quote(old, safe="/"), quote(new, safe="/"))
        for old, new in list(replacements.items())
        if quote(old, safe="/") != old
    )
    return replacements


def update_xml(path: Path, replacements: dict[str, str], with_dates: bool) -> None:
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True, insert_pis=True))
    tree = ET.parse(path, parser=parser)
    names = "|".join(map(re.escape, sorted(replacements, key=len, reverse=True)))
    pattern = re.compile(r"(?<![\w.-])(?:" + names + r")(?![\w.-])")
    modified = False

    def replace(text: str) -> str:
        nonlocal modified
        result = pattern.sub(lambda match: replacements[match[0]], text)
        if not with_dates:
            result = DATED_REFERENCE.sub(
                lambda match: replacements.get(
                    normalize_name(match[0], False), match[0]
                ),
                result,
            )
        modified |= result != text
        return result

    for node in tree.iter():
        if node.text:
            node.text = replace(node.text)
        if node.tail:
            node.tail = replace(node.tail)
        node.attrib.update((key, replace(value)) for key, value in node.attrib.items())
        if node.tag == "{http://www.isotc211.org/2005/gmd}MD_Format":
            name = node.find("./{*}name/{*}CharacterString")
            if (
                name is not None
                and name.text
                and name.text.strip().casefold() in FORMAT_NAMES
            ):
                name.text = "FlatGeobuf"
                version = node.find("./{*}version/{*}CharacterString")
                if version is not None:
                    version.text = "3.0.1"
                modified = True

    if modified:
        tree.write(path, encoding="utf-8", xml_declaration=True)


async def prepare_tree(
    source: Path,
    target: Path,
    output_dir: Path,
    product: Product,
    with_dates: bool,
    inputs: list[Path],
    legend_folder: Path | None = None,
) -> tuple[Path, Path, float]:
    primary_inputs = [
        path
        for path in inputs
        if not product.template.requires_mask or not is_urban_mask(path.stem)
    ]
    main_input = primary_file(
        [path for path in primary_inputs if path.suffix.lower() in VECTOR_SUFFIXES],
        product.name,
        product,
        "main FGB or GPKG",
    )
    xml_input = primary_file(
        [path for path in primary_inputs if path.suffix.lower() == ".xml"],
        main_input.stem,
        product,
        "product XML",
    )
    main = Path(f"{product.name}.fgb")
    xml = Path(f"{product.name}.xml")
    paths: dict[Path, Path] = {}
    for original in inputs:
        if original.name.endswith(("_stac.json", "_odata.json")) and same_product(
            original.stem.rsplit("_", 1)[0], product
        ):
            continue
        if (
            original.parent == output_dir
            and original.suffix.lower() == ".tar"
            and same_product(original.stem, product)
        ):
            continue
        if original == main_input:
            final = main
        elif original == xml_input:
            final = xml
        else:
            final = destination_path(original, source, product, with_dates)
        path = target / final
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            raise ValueError(f"Multiple input files map to {final}")
        if original.suffix.lower() == ".gpkg":
            main_layer, *other_layers = await conversion_layers(original)
            await convert_layer(original, path, main_layer)
            for layer in other_layers:
                slug = re.sub(r"[^\w.-]+", "_", layer).strip("._") or "layer"
                extra = path.with_stem(f"{path.stem}_{slug}")
                if product.template.requires_mask and is_urban_mask(layer):
                    extra = target / (product.name.replace("_STL_", "_UM_", 1) + ".fgb")
                if extra.exists():
                    raise ValueError(
                        f"Multiple layers or files map to {extra.relative_to(target)}"
                    )
                await convert_layer(original, extra, layer)
        else:
            await run_file_work(shutil.copy2, original, path)
        paths[original] = final

    mtime = await run_file_work(finish_tree, source, target, product, with_dates, paths, legend_folder)
    return target / main, target / xml, mtime


def finish_tree(
    source: Path,
    target: Path,
    product: Product,
    with_dates: bool,
    paths: dict[Path, Path],
    legend_folder: Path | None = None,
) -> float:
    if product.template.requires_mask and not any(
        is_urban_mask(path.stem) for path in target.rglob("*.fgb")
    ):
        raise ValueError("Missing required STL Urban Mask FGB or GPKG")
    for old, final in paths.items():
        if final.suffix == ".xml":
            update_xml(
                target / final,
                references(source, old, final, paths, with_dates, product),
                with_dates,
            )
    copy_legends(target, product, legend_folder)
    # Zipper includes file modes in the ZIP headers. Match regular data files
    # as extracted by the upload pipeline, independent of the input umask.
    for path in target.rglob("*"):
        if path.is_file():
            path.chmod(0o644)
    return max(path.stat().st_mtime for path in paths)
