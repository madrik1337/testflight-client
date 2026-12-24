"""Wrappers around the external programs: Apple client, decryptor, tldump."""
import asyncio
import json
import os
import plistlib
import re
import sys
import tempfile
import zipfile
from pathlib import Path

from .errors import AuthError, CredentialError, JobError, Transient, classify, describe

TESTFLIGHT = "apple-auth-testflight"
UNFAIRPLAY = "unfairplay"
TLDUMP = os.environ.get("TLDUMP", "/opt/tldump/tldump.py")


async def run(*command, timeout: int) -> tuple[int, str, str]:
    process = await asyncio.create_subprocess_exec(
        *map(str, command), stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException as ex:
        if process.returncode is None:
            process.kill()
            await process.wait()
        if isinstance(ex, asyncio.TimeoutError):
            raise Transient(f"{Path(str(command[0])).name} timed out after {timeout}s") from None
        raise
    return process.returncode, out.decode(errors="replace"), err.decode(errors="replace")


class TestFlight:
    def __init__(self, config):
        self.config = config

    async def _call(self, *arguments, timeout: int) -> None:
        code, _, err = await run(TESTFLIGHT, *arguments, timeout=timeout)
        if code:
            raise classify(err)

    async def catalog(self):
        if not self.config.session.exists():
            raise AuthError("tf-session.json is missing: log in first")
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "catalog.json"
            await self._call("--tf-catalog", "--tf-session", self.config.session,
                             "--output", output, timeout=120)
            return json.loads(output.read_text())

    async def renew(self) -> None:
        """Open a new TestFlight session from the saved Store cookies, without 2FA."""
        if not self.config.context.exists():
            raise AuthError("store-context.json is missing: log in first")
        code, _, err = await run(sys.executable, "-m", "tfclient.login", "--renew", timeout=180)
        if code:
            raise classify(err)

    async def download(self, output: Path) -> None:
        try:
            await self._call("--tf-download", self.config.bundle, "--tf-session",
                             self.config.session, "--output", output, timeout=3600)
        except (AuthError, Transient) as ex:
            raise JobError(f"download: {describe(ex)}") from ex


def ipa_version(ipa: Path) -> tuple[str, str]:
    with zipfile.ZipFile(ipa) as archive:
        for name in archive.namelist():
            if re.fullmatch(r"Payload/[^/]+\.app/Info\.plist", name):
                info = plistlib.loads(archive.read(name))
                return str(info["CFBundleShortVersionString"]), str(info["CFBundleVersion"])
    raise JobError("the IPA has no Info.plist")


async def decrypt(source: Path, output: Path, credential: Path) -> None:
    if not credential.exists():
        raise CredentialError("credential.bin is missing")
    if credential.stat().st_size == 16:
        raise CredentialError("credential.bin is a 16-byte device key, a Mac model is required")
    code, _, err = await run(
        UNFAIRPLAY, "decrypt", "--input", source, "--output", output,
        "--report", output.with_suffix(".json"), "--model", credential,
        "--strip-account-data", timeout=1800)
    if code:
        raise CredentialError("decrypt: " + (" ".join(err.split())[-500:] or f"exit code {code}"))


async def dump_layer(ipa: Path, folder: Path) -> list[Path]:
    code, out, err = await run(sys.executable, TLDUMP, ipa, "-o", folder, timeout=1800)
    if code:
        raise JobError("tldump: " + (" ".join((err or out).split())[-500:] or f"exit code {code}"))
    return layer_files(folder)


def layer_files(folder: Path) -> list[Path]:
    """layer<N>.tl and layer<N>.diff, without the delta, dump and baseline files."""
    schemas = [path for path in folder.glob("layer*.tl") if re.fullmatch(r"layer[1-9]\d*\.tl", path.name)]
    if len(schemas) != 1:
        raise JobError(f"tldump: expected one layer file, found {len(schemas)}")
    diff = schemas[0].with_suffix(".diff")
    if not diff.exists():
        raise JobError("tldump: no diff file, the baseline schema was probably unavailable")
    return [schemas[0], diff]
