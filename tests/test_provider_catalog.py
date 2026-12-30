import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "alethe" / "scripts" / "orchestrate.py"
SYNC = ROOT / "tools" / "sync_providers.py"
spec = importlib.util.spec_from_file_location("catalog_orchestrate", SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
CATALOG = json.loads(runner.PROVIDER_CATALOG_FILE.read_text(encoding="utf-8"))


class ProviderCatalogTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="catalog-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        runner.provider_catalog.cache_clear()
        self.addCleanup(runner.provider_catalog.cache_clear)

    def load(self, text):
        path = self.root / "providers.json"
        if text is not None:
            path.write_text(text, encoding="utf-8")
        with mock.patch.object(runner, "PROVIDER_CATALOG_FILE", path):
            runner.provider_catalog.cache_clear()
            return runner.provider_catalog()

    def test_page_block_is_an_exact_copy_of_the_catalog(self):
        checked = subprocess.run([sys.executable, str(SYNC), "--check"], capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, "run python3 tools/sync_providers.py")

    def test_sync_check_fails_when_the_page_differs(self):
        sync_spec = importlib.util.spec_from_file_location("sync_providers", SYNC)
        sync = importlib.util.module_from_spec(sync_spec)
        sync_spec.loader.exec_module(sync)
        page = self.root / "editor.html"
        page.write_text('<script type="application/json" id="provider-catalog">{}</script>\n', encoding="utf-8")
        with mock.patch.object(sync, "PAGE", page), mock.patch.object(sys, "argv", ["sync_providers.py", "--check"]), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(sync.main(), 1)
        self.assertIn("tools/sync_providers.py", err.getvalue())
        self.assertIn(">{}<", page.read_text(encoding="utf-8"))

    def test_built_in_ids_and_effort_match_the_adapters(self):
        built_in = {key: entry for key, entry in CATALOG["providers"].items() if entry["adapter"] == "built-in"}
        self.assertEqual(set(built_in), set(runner.BUILTIN_PROVIDERS))
        for provider, entry in built_in.items():
            self.assertEqual(entry["effort"], runner.PROVIDER_CAPABILITIES[provider]["effort"], provider)

    def test_every_main_window_a_reader_can_emit_is_in_the_catalog(self):
        emitted = {"claude": runner.CLAUDE_QUOTA_WINDOWS, "codex": runner.CODEX_QUOTA_WINDOWS, "agy": runner.AGY_QUOTA_WINDOWS}
        for provider, names in emitted.items():
            listed = {window["id"] for window in CATALOG["providers"][provider]["windows"]}
            expected = {name for name in names.values() if not name.startswith("3p-")}
            self.assertLessEqual(expected, listed, provider)
        self.assertEqual(runner.main_quota_windows("claude"), ("5h", "week"))
        self.assertEqual(runner.main_quota_windows("codex"), ("5h", "week", "month"))
        self.assertEqual(runner.main_quota_windows("agy"), ("5h", "week"))
        self.assertEqual(runner.main_quota_windows("acme"), ())

    def test_a_valid_catalog_loads(self):
        self.assertEqual(self.load(json.dumps(CATALOG)), CATALOG["providers"])

    def test_only_a_provider_the_runner_knows_counts_as_read(self):
        extra = json.loads(json.dumps(CATALOG))
        extra["providers"]["kiro"]["reader"] = True
        self.load(json.dumps(extra))
        self.assertNotIn("kiro", runner.quota_providers())

    def test_a_missing_or_invalid_catalog_is_a_plan_error(self):
        broken = json.loads(json.dumps(CATALOG))
        del broken["providers"]["claude"]["windows"][0]["id"]
        short = json.loads(json.dumps(CATALOG))
        del short["providers"]["codex"]
        idle = json.loads(json.dumps(CATALOG))
        idle["providers"]["gemini"]["windows"][0]["main"] = False
        cases = {
            "invalid provider gemini": json.dumps(idle),
            "cannot read": None,
            "invalid JSON": "{oops",
            "formatVersion 1": json.dumps({**CATALOG, "formatVersion": 2}),
            "providers object": json.dumps({"formatVersion": 1}),
            "invalid provider claude": json.dumps(broken),
            "no entry for codex": json.dumps(short),
        }
        for message, text in cases.items():
            (self.root / "providers.json").unlink(missing_ok=True)
            with self.subTest(message), self.assertRaisesRegex(runner.PlanError, message):
                self.load(text)

    def test_a_missing_catalog_fails_only_what_needs_it(self):
        with mock.patch.object(runner, "PROVIDER_CATALOG_FILE", self.root / "absent.json"), \
                contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as stopped:
                runner.main(["--version"])
            self.assertEqual(stopped.exception.code, 0)
            with self.assertRaisesRegex(runner.PlanError, "cannot read"):
                runner.quota_providers()


if __name__ == "__main__":
    unittest.main()
