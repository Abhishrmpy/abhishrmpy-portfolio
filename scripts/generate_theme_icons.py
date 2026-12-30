import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "static" / "icons"
ET.register_namespace("", "http://www.w3.org/2000/svg")

MONOCHROME_ICONS = [
    "cplusplus.svg",
    "fastapi.svg",
    "git.svg",
    "github.svg",
    "json.svg",
    "linux.svg",
    "openapi.svg",
    "postgresql.svg",
    "postman.svg",
    "pydantic.svg",
    "sqlalchemy.svg",
    "swagger.svg",
    "vscode.svg",
    "windows.svg",
]

THEMES = {
    "light": "#171717",
    "dark": "#FFFFFF",
}

SKIP_PAINTS = {"none", "transparent", "inherit"}
UNSUPPORTED_TAGS = {
    "linearGradient",
    "radialGradient",
    "mask",
    "pattern",
    "style",
    "filter",
}


def main() -> None:
    for filename in MONOCHROME_ICONS:
        source = SOURCE / filename

        if not source.is_file():
            print(f"MISSING: {filename}")
            continue

        original = ET.parse(source).getroot()
        elements = list(original.iter())

        if any(
            element.tag.split("}")[-1] in UNSUPPORTED_TAGS or "style" in element.attrib
            for element in elements
        ):
            print(f"MANUAL REVIEW: {filename}")
            continue

        for theme, color in THEMES.items():
            root = ET.parse(source).getroot()
            root.set("color", color)

            if "fill" not in root.attrib:
                root.set("fill", color)

            for element in root.iter():
                for attribute in ("fill", "stroke", "color"):
                    value = element.get(attribute)

                    if value is None:
                        continue

                    if value.lower() in SKIP_PAINTS:
                        continue

                    if value.startswith("url("):
                        continue

                    element.set(attribute, color)

            destination = SOURCE / theme / filename
            destination.parent.mkdir(parents=True, exist_ok=True)

            ET.ElementTree(root).write(
                destination,
                encoding="utf-8",
                xml_declaration=True,
            )

            print(f"GENERATED: {destination.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
