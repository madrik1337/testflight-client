"""What changed in the TL schema since the previous build."""
import re
from pathlib import Path

from .errors import JobError


def read(path: Path) -> dict:
    """The id is a CRC of the definition, so it changes together with the schema."""
    section, ids = "types", {}
    for line in path.read_text().splitlines():
        if line.startswith("---"):
            section = line.strip("-")
        elif found := re.match(r"([\w.]+)#([0-9a-f]+) ", line):
            ids[f"{section}/{found[1]}"] = int(found[2], 16)
    if not ids:
        raise JobError(f"no definitions in {path.name}")
    return {"number": int(re.search(r"\d+", path.name)[0]), "ids": ids}


def summary(previous: dict | None, current: dict) -> str:
    if not previous or previous["number"] < current["number"]:
        return f"New layer - {current['number']}"
    if previous["number"] > current["number"]:
        return f"Layer rolled back - {current['number']}"
    old, new = previous["ids"], current["ids"]
    changes = sum(old.get(name) != new.get(name) for name in old.keys() | new.keys())
    return f"Layer changes - {changes}" if changes else "No layer changes"
