"""Validate market indexes and build official-format MoviePilot Release ZIPs."""

import argparse
import ast
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ID = "DomesticSubscribe"
DIRECTORY = PLUGIN_ID.lower()
GENERATIONS = ("v2", "v3")
COMMON_FILES = ("catalogue.py", "config.py", "runner.py", "subscription.py", "ui.py")


def plugin_dir(generation):
    return ROOT / f"plugins.{generation}" / DIRECTORY


def read_manifest(generation):
    path = ROOT / f"package.{generation}.json"
    return json.loads(path.read_text(encoding="utf-8"))[PLUGIN_ID]


def check():
    tags = set()
    for generation in GENERATIONS:
        entry = read_manifest(generation)
        directory = plugin_dir(generation)
        tree = ast.parse((directory / "__init__.py").read_text(encoding="utf-8"))
        plugin = next((node for node in tree.body
                       if isinstance(node, ast.ClassDef) and node.name == PLUGIN_ID), None)
        if plugin is None:
            raise ValueError(f"{generation}: missing class {PLUGIN_ID}")
        attrs = {
            node.targets[0].id: ast.literal_eval(node.value)
            for node in plugin.body
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
        }
        for field, attr in (("name", "plugin_name"), ("description", "plugin_desc"),
                            ("version", "plugin_version"), ("icon", "plugin_icon"),
                            ("author", "plugin_author"), ("level", "auth_level")):
            if entry[field] != attrs.get(attr):
                raise ValueError(f"{generation}: {field} does not match {attr}")
        if not (ROOT / "icons" / entry["icon"]).is_file():
            raise ValueError(f"{generation}: missing market icon")
        if not (directory / "README.md").is_file():
            raise ValueError(f"{generation}: missing plugin instructions")
        version = entry["version"]
        tag = f"{PLUGIN_ID}_v{version}"
        if tag in tags or f"v{version}" not in entry["history"] or not entry["release"]:
            raise ValueError(f"{generation}: invalid Release metadata")
        tags.add(tag)
        if generation == "v2" and entry.get("v3") is not False:
            raise ValueError("The V2 implementation must be disabled as a V3 fallback")
        for file in directory.glob("*.py"):
            ast.parse(file.read_text(encoding="utf-8"), filename=str(file))
        print(f"{generation}: {PLUGIN_ID} {version} ({entry['system_version']})")
    for filename in COMMON_FILES:
        if (plugin_dir("v2") / filename).read_bytes() != (plugin_dir("v3") / filename).read_bytes():
            raise ValueError(f"Common file differs across generations: {filename}")


def build(generation, output):
    entry = read_manifest(generation)
    source = plugin_dir(generation)
    output.mkdir(parents=True, exist_ok=True)
    file = output / f"{DIRECTORY}_v{entry['version']}.zip"
    with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as bundle:
        for member in sorted(source.iterdir()):
            if member.is_file() and member.suffix in {".py", ".md"}:
                bundle.write(member, member.relative_to(source.parent))
    with zipfile.ZipFile(file) as bundle:
        if bundle.testzip() is not None or f"{DIRECTORY}/__init__.py" not in bundle.namelist():
            raise ValueError(f"Invalid Release ZIP: {file}")
    print(file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", choices=GENERATIONS)
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    arguments = parser.parse_args()
    check()
    if arguments.generation:
        build(arguments.generation, arguments.output)
