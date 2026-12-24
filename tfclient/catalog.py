"""Find the newest Telegram iOS build in a TestFlight catalog."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .errors import NotTester, Transient

MSK = timezone(timedelta(hours=3))
APP_KEYS = ("appAdamId", "adamId", "appId")


@dataclass(frozen=True)
class Build:
    version: str
    number: str
    released: datetime

    def caption(self) -> str:
        date = self.released.astimezone(MSK).strftime("%H:%M:%S %d.%m.%Y")
        return f"Telegram Beta {self.version} ({self.number})\nRelease: {date} UTC+3"


def parse_date(value) -> datetime:
    """Apple sends UTC. Accept ISO strings and epoch seconds/milliseconds."""
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _walk(node):
    if isinstance(node, dict):
        yield node
        for child in node.values():
            yield from _walk(child)
    elif isinstance(node, list):
        for child in node:
            yield from _walk(child)


def _order(build: Build):
    return build.released, int(build.number) if build.number.isdigit() else 0


def latest_build(catalog, app_id: str, bundle: str) -> Build:
    apps = [node for node in _walk(catalog)
            if any(str(node.get(key)) == app_id for key in APP_KEYS)
            or bundle in (node.get("bundleId"), node.get("bundleIdentifier"))]
    if not apps:
        if not any(key in node for node in _walk(catalog) for key in APP_KEYS):
            raise Transient("TestFlight returned an empty catalog")
        raise NotTester(f"app {app_id} is not in the tester's list")
    builds = []
    for app in apps:
        for node in _walk(app):
            platform = str(node.get("platform") or "ios").lower()
            if not (node.get("cfBundleShortVersion") and node.get("cfBundleVersion")
                    and node.get("releaseDate")) or platform not in ("ios", "iphoneos", "1"):
                continue
            try:
                released = parse_date(node["releaseDate"])
            except (ValueError, AttributeError, OverflowError) as ex:
                raise Transient(f"unknown releaseDate format: {node['releaseDate']!r}") from ex
            builds.append(Build(str(node["cfBundleShortVersion"]), str(node["cfBundleVersion"]), released))
    if not builds:
        raise Transient("Telegram is in the catalog, but no iOS build was found in it")
    return max(builds, key=_order)
