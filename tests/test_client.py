import plistlib
import tempfile
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tfclient import layer, pipeline, tools
from tfclient.catalog import latest_build, parse_date
from tfclient.config import Config
from tfclient.errors import AuthError, JobError, NotTester, Transient, classify, describe

BUNDLE, APP = "ph.telegra.Telegraph", "686449807"
SCHEMA = """// LAYER 228
// source: embedded table

---types---

boolTrue#997275b5 = Bool;
peerUser#59511722 user_id:long = Peer;
userEmpty#d3bc4b7a id:long = User;  // [NEW]

---functions---

help.getConfig#c4f9186b = Config;
"""


def catalog(number="123", version="13.3", date="2026-12-12T10:13:56Z"):
    return {"data": [{"appId": 1}], "resolvedAppDetails": [
        {"appAdamId": 1, "bundleId": "com.other", "platforms": [{"platform": "ios", "build": {
            "cfBundleShortVersion": "99", "cfBundleVersion": "999999", "releaseDate": "2027-01-01T00:00:00Z"}}]},
        {"appAdamId": int(APP), "bundleId": BUNDLE, "platforms": [{"platform": "ios", "build": {
            "cfBundleShortVersion": version, "cfBundleVersion": number, "releaseDate": date}}]}]}


class FakeTestFlight:
    def __init__(self, *results, ipa=("13.3", "123")):
        self.results, self.ipa, self.renewals, self.downloads = list(results), ipa, 0, 0

    async def catalog(self):
        result = self.results.pop(0) if len(self.results) > 1 else self.results[0]
        if isinstance(result, BaseException):
            raise result
        return result

    async def renew(self):
        self.renewals += 1

    async def download(self, output):
        self.downloads += 1
        with zipfile.ZipFile(output, "w") as archive:
            archive.writestr("Payload/Telegram.app/Info.plist", plistlib.dumps(
                {"CFBundleShortVersionString": self.ipa[0], "CFBundleVersion": self.ipa[1]}))


class Pipeline(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Config(data=Path(folder.name))

        async def decrypt(source, output, credential):
            output.write_bytes(b"ipa")

        async def dump(ipa, out):
            out.mkdir()
            (out / "layer228.tl").write_text(SCHEMA)
            (out / "layer228.diff").write_text("x")
            return tools.layer_files(out)

        for name, fake in (("decrypt", decrypt), ("dump_layer", dump)):
            patch = mock.patch.object(tools, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    async def test_saves_a_build_once(self):
        testflight = FakeTestFlight(catalog())
        self.assertIn("New layer - 228", await pipeline.run(self.config, testflight))
        self.assertEqual(sorted(path.name for path in (self.config.out / "13.3-123").iterdir()),
                         ["Telegram-13.3-123-decrypted.ipa", "layer228.diff", "layer228.tl"])
        self.assertIn("Already in", await pipeline.run(self.config, testflight))
        self.assertEqual((testflight.downloads, list(self.config.work.iterdir())), (1, []))

    async def test_layer_is_compared_with_the_previous_build(self):
        await pipeline.run(self.config, FakeTestFlight(catalog()))
        text = await pipeline.run(self.config, FakeTestFlight(catalog("124"), ipa=("13.3", "124")))
        self.assertIn("No layer changes", text)

    async def test_expired_session_is_renewed(self):
        testflight = FakeTestFlight(AuthError("HTTP 401"), catalog())
        await pipeline.run(self.config, testflight)
        self.assertEqual(testflight.renewals, 1)

    async def test_other_build_in_the_download_is_not_saved(self):
        with self.assertRaises(JobError):
            await pipeline.run(self.config, FakeTestFlight(catalog(), ipa=("13.3", "124")))
        self.assertEqual((list(self.config.out.iterdir()), list(self.config.work.iterdir())), ([], []))


class Parsing(unittest.TestCase):
    def test_classify(self):
        for text, kind in (("TestFlight request rejected (HTTP 504)", Transient),
                           ("TestFlight request rejected (HTTP 500)", Transient), ("", Transient),
                           ("TestFlight request rejected (HTTP 401)", AuthError),
                           ("TestFlight session creation rejected (HTTP 400) code 102", AuthError),
                           ("TestFlight session creation rejected (HTTP 503)", Transient),
                           ("TestFlight session creation rejected (HTTP 429)", Transient),
                           ("Could not resolve host", Transient)):
            error = classify(text)
            self.assertIs(type(error), kind, text)
            self.assertTrue(str(error))
        self.assertEqual(describe(TimeoutError()), "TimeoutError")

    def test_catalog(self):
        self.assertEqual(latest_build(catalog(), APP, BUNDLE).number, "123")
        both = catalog()
        both["resolvedAppDetails"] += catalog("124", date="2026-12-13T10:00:00Z")["resolvedAppDetails"]
        self.assertEqual(latest_build(both, APP, BUNDLE).number, "124")
        with self.assertRaises(Transient):
            latest_build({"data": []}, APP, BUNDLE)
        with self.assertRaises(NotTester):
            latest_build({"data": [{"appId": 1}]}, APP, BUNDLE)

    def test_dates(self):
        want = datetime(2026, 12, 12, 10, 13, 56, tzinfo=timezone.utc)
        for value in ("2026-12-12T10:13:56Z", "2026-12-12T10:13:56", "2026-12-12T13:13:56+03:00",
                      int(want.timestamp()), int(want.timestamp() * 1000)):
            self.assertEqual(parse_date(value), want, value)

    def test_layer_files(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            for name in ("layer228.tl", "layer228_delta.tl", "baseline_layer227.tl", "layer228_dump.json"):
                (folder / name).touch()
            with self.assertRaises(JobError):
                tools.layer_files(folder)
            (folder / "layer228.diff").touch()
            self.assertEqual([p.name for p in tools.layer_files(folder)], ["layer228.tl", "layer228.diff"])


class Layer(unittest.TestCase):
    def read(self, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "layer228.tl"
            path.write_text(text)
            return layer.read(path)

    def test_counts_added_removed_and_changed_definitions_once(self):
        old = self.read(SCHEMA)
        new = self.read(SCHEMA.replace("59511722", "11111111")                          # changed
                        .replace("userEmpty#d3bc4b7a id:long = User;  // [NEW]\n", "")  # removed
                        .replace("---functions---\n", "---functions---\n\nhelp.test#c0e202f7 = Bool;\n"
                                                      "help.test2#c0e202f8 = Bool;"))    # two added
        self.assertEqual(layer.summary(old, new), "Layer changes - 4")

    def test_rendering_differences_are_not_changes(self):
        new = self.read(SCHEMA.replace("  // [NEW]", "").replace("LAYER 228", "LAYER 228 again")
                        .replace("id:long = User", "flags:# bot:flags.1?true id:long = User"))
        self.assertEqual(layer.summary(self.read(SCHEMA), new), "No layer changes")
        self.assertEqual(self.read("---types---\nstorage.fileJpeg#7efe0e = storage.FileType;\n"),
                         self.read("---types---\nstorage.fileJpeg#007efe0e = storage.FileType;\n"))

    def test_empty_schema_is_an_error(self):
        with self.assertRaises(JobError):
            self.read("// LAYER 228\n")


class RealProcess(unittest.IsolatedAsyncioTestCase):
    async def test_client_exit_code_and_timeout(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "client"
            script.write_text("#!/bin/sh\necho 'Error: TestFlight request rejected (HTTP 502)' >&2\nexit 1\n")
            script.chmod(0o755)
            config = Config(data=Path(folder))
            config.session.write_text("{}")
            with mock.patch.object(tools, "TESTFLIGHT", str(script)):
                with self.assertRaises(Transient):
                    await tools.TestFlight(config).catalog()
        with self.assertRaises(Transient):
            await tools.run("sleep", "30", timeout=0.2)


if __name__ == "__main__":
    unittest.main()
