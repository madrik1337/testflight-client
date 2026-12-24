"""Check TestFlight -> download -> decrypt -> dump layer -> data/out/<version>-<build>/."""
import asyncio
import logging
import tempfile
from pathlib import Path

from . import layer, tools
from .catalog import Build, latest_build
from .errors import AuthError, JobError, describe

log = logging.getLogger("tfclient")


async def fetch(config, testflight) -> Build:
    try:
        catalog = await testflight.catalog()
    except AuthError as ex:
        log.warning("session rejected, renewing: %s", describe(ex))
        await testflight.renew()
        catalog = await testflight.catalog()
    return latest_build(catalog, config.app_id, config.bundle)


def previous_layer(config) -> dict | None:
    """The layer of the build finished last."""
    schemas = list(config.out.glob("*/layer*.tl"))
    return layer.read(max(schemas, key=lambda path: path.stat().st_mtime)) if schemas else None


async def prepare(config, testflight, build: Build) -> tuple[Path, bool]:
    """Return the folder of the build and whether it is new."""
    target = config.out / f"{build.version}-{build.number}"
    if target.exists():
        return target, False
    config.work.mkdir(parents=True, exist_ok=True)
    config.out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=config.work) as folder:
        folder = Path(folder)
        encrypted = folder / "encrypted.ipa"
        ipa = folder / f"Telegram-{build.version}-{build.number}-decrypted.ipa"
        log.info("build %s (%s): downloading", build.version, build.number)
        await testflight.download(encrypted)
        found = await asyncio.to_thread(tools.ipa_version, encrypted)
        if found != (build.version, build.number):
            raise JobError(f"downloaded {found[0]} ({found[1]}) instead of "
                           f"{build.version} ({build.number})")
        log.info("decrypting")
        await tools.decrypt(encrypted, ipa, config.credential)
        log.info("dumping layer")
        schema = await tools.dump_layer(ipa, folder / "layer")
        output = folder / "ready"
        output.mkdir()
        for path in (ipa, *schema):
            path.rename(output / path.name)
        output.rename(target)     # only a complete build appears in data/out
    return target, True


async def run(config, testflight) -> str:
    build = await fetch(config, testflight)
    previous = previous_layer(config)
    target, new = await prepare(config, testflight, build)
    if not new:
        return f"{build.caption()}\nAlready in {target}"
    current = layer.read(next(target.glob("layer*.tl")))
    return f"{build.caption()}\n{layer.summary(previous, current)}\nSaved to {target}"
