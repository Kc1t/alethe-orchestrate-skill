import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "alethe" / "scripts" / "orchestrate.py"
TEMPLATE = ROOT / "skills" / "alethe" / "assets" / "editor.html"
spec = importlib.util.spec_from_file_location("editor_orchestrate", SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
NODE = shutil.which("node")


class EditorTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="editor-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.policy = self.root / "policy.json"
        patcher = mock.patch.dict(os.environ, {
            "CODEX_HOME": str(self.root / "codex"),
            "ALETHE_OPENCODE_QUOTA": "off",
            "ALETHE_ORCHESTRATE_POLICY": str(self.policy),
            "ALETHE_ORCHESTRATE_PLAYBOOKS": str(self.root / "alethe-playbooks.yaml"),
        })
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = runner.main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def blocks(self, page):
        yaml = re.search(r'<script type="text/yaml" id="playbooks-yaml">\n(.*?)\n</script>', page, re.S).group(1)
        usage = re.search(r'<script type="application/json" id="live-usage">(.*?)</script>', page).group(1)
        prices = re.search(r'<script type="application/json" id="model-prices">(.*?)</script>', page).group(1)
        return yaml, json.loads(usage), json.loads(prices)

    def test_template_has_one_slot_for_each_block_and_no_external_resources(self):
        page = TEMPLATE.read_text(encoding="utf-8")
        self.assertEqual(page.count(runner.EDITOR_PLAYBOOKS_SLOT), 1)
        self.assertEqual(page.count(runner.EDITOR_USAGE_SLOT), 1)
        self.assertEqual(page.count(runner.EDITOR_PRICES_SLOT), 1)
        self.assertNotRegex(page, r'<(?:script|link|img)[^>]+(?:src|href)="https?:')

    @unittest.skipUnless(NODE, "JavaScript DOM fixture requires Node")
    def test_trace_renders_untrusted_titles_models_and_reasons_as_text(self):
        source = TEMPLATE.read_text(encoding="utf-8")
        function = source.split("function traceSection(graph) {", 1)[1].split("function renderPanel", 1)[0]
        attack = '<img src=x onerror="throw new Error(1)">'
        javascript = r'''
const attack = ATTACK;
class Element {
  constructor(tag, props = {}, children = []) { this.tag = tag; Object.assign(this, props); this.children = children; }
  append(...children) { this.children.push(...children); }
  set innerHTML(value) { throw new Error('untrusted HTML rendered'); }
}
const h = (tag, props, children = []) => new Element(tag, props, children);
const document = { createTextNode: (textContent) => new Element('#text', { textContent }) };
const AGENTS = { p: attack }, ROUTES = { r: { label: attack } };
const state = { providers: [], budget: 'normal', task: 'task', checks: 'checks', spent: 'spent' };
const TASKS = { task: { label: 'task' } }, USAGE_PRESETS = {}, CHECKS = { checks: 'checks' }, SPENT = { spent: 'spent' };
const usageKey = () => 'custom', condText = () => attack, modelName = (provider, model) => model;
const spareOf = () => null;
function traceSection(graph) { FUNCTION
const node = { type: 'role', id: 'a', title: attack, workers: 1, resolved: {
  final: { provider: 'p', model: attack, effort: attack, via: 'r', tier: attack },
  base: { provider: 'p' }, chosen: { cond: {} }, switched: true, stuck: true, spent: 'p'
}};
console.log(JSON.stringify(traceSection({ nodes: [node], sim: { reached: new Set(['a']) } })));
'''.replace("ATTACK", json.dumps(attack)).replace("FUNCTION", function)
        result = subprocess.run([NODE, "-e", javascript], capture_output=True, text=True, check=True)
        tree = json.loads(result.stdout)
        texts = []

        def visit(node):
            self.assertIn(node["tag"], ("div", "span", "b", "h4", "#text"))
            texts.append(node.get("textContent", ""))
            for child in node["children"]:
                visit(child)

        visit(tree)
        self.assertGreaterEqual(sum(attack in text for text in texts), 5)

    def test_editor_embeds_the_effective_playbooks_and_live_quota_without_opening(self):
        now = dt.datetime.now(dt.timezone.utc)
        runner.save_usage(self.policy, {"provider": "claude", "source": "fixture", "observedAt": now.isoformat(), "windows": {
            "5h": {"usedPercent": 26.4, "resetsAt": (now + dt.timedelta(hours=2)).isoformat()},
            "week": {"usedPercent": 69, "resetsAt": (now + dt.timedelta(hours=48, minutes=30)).isoformat()}}})
        target = self.root / "out" / "page.html"
        with mock.patch.object(runner, "open_page") as browser:
            code, out, err = self.call("editor", "--no-open", "--out", target, "--policy", self.policy)
        self.assertEqual(code, 0, err)
        browser.assert_not_called()
        payload = json.loads(out)
        self.assertEqual(Path(payload["path"]), target.resolve())
        self.assertFalse(payload["opened"])
        self.assertEqual(payload["liveUsage"], ["claude"])
        yaml, usage, _ = self.blocks(target.read_text(encoding="utf-8"))
        self.assertEqual(yaml, runner.bundled_playbooks_path().read_text(encoding="utf-8").rstrip("\n"))
        self.assertEqual(usage, {"claude": {"short": 26, "week": 69, "opus": 0, "reset": 49, "expires": None}})

    def write_playbooks_with_opencode(self):
        copy = Path(os.environ["ALETHE_ORCHESTRATE_PLAYBOOKS"])
        text = runner.bundled_playbooks_path().read_text(encoding="utf-8")
        copy.write_text(text.replace("providers: [claude, codex]", "providers: [claude, codex, opencode]", 1),
                        encoding="utf-8")

    def test_editor_emits_opencode_short_week_and_month_from_a_saved_go_reading(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_playbooks_with_opencode()
        for reading in (
            {"provider": "claude", "source": "fixture", "observedAt": now.isoformat(), "windows": {
                "5h": {"usedPercent": 26.4, "resetsAt": (now + dt.timedelta(hours=2)).isoformat()},
                "week": {"usedPercent": 69, "resetsAt": (now + dt.timedelta(hours=48, minutes=30)).isoformat()}}},
            {"provider": "opencode", "source": "fixture", "observedAt": now.isoformat(), "windows": {
                "5h": {"usedPercent": 31.4, "resetsAt": (now + dt.timedelta(hours=3)).isoformat()},
                "week": {"usedPercent": 54, "resetsAt": (now + dt.timedelta(days=4, minutes=30)).isoformat()},
                "month": {"usedPercent": 72, "resetsAt": (now + dt.timedelta(days=20)).isoformat()}}},
        ):
            runner.save_usage(self.policy, reading)
        target = self.root / "out" / "page.html"
        with mock.patch.object(runner, "open_page") as browser:
            code, out, err = self.call("editor", "--no-open", "--out", target, "--policy", self.policy)
        self.assertEqual(code, 0, err)
        browser.assert_not_called()
        self.assertEqual(json.loads(out)["liveUsage"], ["claude", "opencode"])
        _, usage, _ = self.blocks(target.read_text(encoding="utf-8"))
        self.assertEqual(usage["opencode"], {"short": 31, "week": 54, "month": 72, "reset": 97, "expires": None})

    def test_editor_leaves_opencode_out_of_live_usage_without_a_reading(self):
        now = dt.datetime.now(dt.timezone.utc)
        self.write_playbooks_with_opencode()
        runner.save_usage(self.policy, {"provider": "claude", "source": "fixture", "observedAt": now.isoformat(), "windows": {
            "5h": {"usedPercent": 26.4, "resetsAt": (now + dt.timedelta(hours=2)).isoformat()},
            "week": {"usedPercent": 69, "resetsAt": (now + dt.timedelta(hours=48, minutes=30)).isoformat()}}})
        with mock.patch.object(runner, "open_page") as browser:
            code, out, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        browser.assert_not_called()
        self.assertEqual(json.loads(out)["liveUsage"], ["claude"])
        _, usage, _ = self.blocks(self.policy.with_name(runner.EDITOR_FILE).read_text(encoding="utf-8"))
        self.assertNotIn("opencode", usage)

    def test_template_draws_opencode_like_codex_with_a_month_window(self):
        page = TEMPLATE.read_text(encoding="utf-8")
        entries = {found.group(1): found.group(0)
                   for found in re.finditer(r"^  (codex|opencode): \{$.*?^  \},$", page, re.S | re.M)}
        codex, opencode = entries["codex"], entries["opencode"]
        self.assertIn("label: 'OpenCode'", opencode)
        self.assertIn(re.search(r"windows: \[.*?\],", codex, re.S).group(0), opencode)
        self.assertIn("...(state.providers.includes('opencode') ? ['opencode-5h-above:80', "
                      "'opencode-week-above:80'] : []),", page)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_quota_rule_text_names_the_opencode_windows_and_label(self):
        page = TEMPLATE.read_text(encoding="utf-8")
        script = self.root / "opencode-text.js"
        script.write_text(
            page[page.index("const PROVIDERS = {"):page.index("const ROUTES = {")]
            + page[page.index("const AGENTS = Object.fromEntries"):page.index("const modelIdOf")]
            + page[page.index("const PID = Object.keys(PROVIDERS)"):page.index("const condList = (c) =>")]
            + "\nprocess.stdout.write(JSON.stringify(['opencode-5h-above:80', 'opencode-week-above:80', "
              "'opencode-month-above:60', 'opencode-low', 'opencode-spare'].map(condLabel)))\n",
            encoding="utf-8")
        completed = subprocess.run([NODE, str(script)], capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(completed.stdout), [
            "OpenCode 5h over 80%", "OpenCode week over 80%", "OpenCode month over 60%",
            "OpenCode low", "OpenCode quota would be lost"])

    def test_editor_prefers_the_user_copy_escapes_script_ends_and_opens_the_page(self):
        copy = Path(os.environ["ALETHE_ORCHESTRATE_PLAYBOOKS"])
        text = runner.bundled_playbooks_path().read_text(encoding="utf-8")
        copy.write_text(text.replace("version: 1\n", "version: 1\n# ends with </SCRIPT> on purpose\n", 1), encoding="utf-8")
        with mock.patch.object(runner, "open_page", return_value=True) as browser:
            code, out, err = self.call("editor", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        page_path = self.policy.with_name(runner.EDITOR_FILE)
        browser.assert_called_once_with(page_path.resolve())
        self.assertTrue(json.loads(out)["opened"])
        page = page_path.read_text(encoding="utf-8")
        self.assertIn("<\\/SCRIPT>", page)
        self.assertNotIn("</SCRIPT>", page)

    def test_editor_carries_the_input_and_output_price_of_every_model_in_the_price_table(self):
        self.policy.with_name(runner.USER_PRICES_FILE).write_text(json.dumps({"models": {
            "claude/sonnet": {"input": 7},
            "acme/big": {"input": 12, "output": 40, "source": "https://example.test/prices", "asOf": "2026-10-01"},
        }}), encoding="utf-8")
        code, _, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        _, _, prices = self.blocks(self.policy.with_name(runner.EDITOR_FILE).read_text(encoding="utf-8"))
        bundled = json.loads((ROOT / "skills" / "alethe" / runner.PRICES_FILE).read_text(encoding="utf-8"))["models"]
        self.assertEqual(set(prices), set(bundled) | {"acme/big"})
        self.assertEqual(prices["claude/sonnet"], {"input": 7, "output": bundled["claude/sonnet"]["output"]})
        self.assertEqual(prices["acme/big"], {"input": 12, "output": 40})
        self.assertTrue(all(set(entry) == {"input", "output"} for entry in prices.values()))

    def test_a_broken_price_table_leaves_the_prices_block_empty(self):
        self.policy.with_name(runner.USER_PRICES_FILE).write_text("{oops", encoding="utf-8")
        code, _, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.blocks(self.policy.with_name(runner.EDITOR_FILE).read_text(encoding="utf-8"))[2], {})

    def test_editor_refuses_a_broken_playbooks_copy(self):
        Path(os.environ["ALETHE_ORCHESTRATE_PLAYBOOKS"]).write_text("version: 1\nplaybooks: [oops\n", encoding="utf-8")
        code, _, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 2)
        self.assertIn("invalid playbooks", err)
        self.assertFalse(self.policy.with_name(runner.EDITOR_FILE).exists())

    @unittest.skipUnless(NODE, "node is not installed")
    def test_page_keeps_every_saved_routing_preset(self):
        page = TEMPLATE.read_text(encoding="utf-8")
        presets = (page[page.index("const role = (name"):page.index("const workflows = {}")]
                   + page[page.index("const plainValue"):page.index("const SAVED_ROUTING")])
        ordered = page[page.index("function ordered(obj, keys)"):page.index("function exportData()")]
        saved = {
            "basedOn": "performance",
            "roles": [{"name": "builder", "agent": "claude", "model": "sonnet", "effort": "medium", "readOnly": False}],
            "rules": [{"when": {}, "role": "builder"}],
            "presets": {
                "economy": {
                    "roles": [{"name": "handyman", "agent": "opencode", "model": "opencode-go/glm-5.3",
                               "effort": "default", "readOnly": True}],
                    "rules": [{"when": {"efforts": ["light"]}, "onlyIf": [{"agent": "claude", "window": "opus", "below": 50}],
                               "role": "handyman"}],
                },
                "unknown": {"roles": [], "rules": []},
            },
        }
        script = self.root / "routing.js"
        script.write_text(presets + ordered + r'''
const saved = JSON.parse(require('fs').readFileSync(0, 'utf8'))
const found = savedRouting(saved)
const routes = {}
Object.entries(ROUTING).forEach(([key, preset]) => {
  routes[`routing:${key}`] = { id: `routing:${key}`, kind: 'routing', key, ...clone(preset), ...(found[key] ?? {}) }
})
process.stdout.write(JSON.stringify({ found: Object.keys(found).sort(), out: routingData(routes, 'routing:performance'),
  legacy: Object.keys(savedRouting({ basedOn: 'economy', roles: [], rules: [] })) }))
''', encoding="utf-8")
        completed = subprocess.run([NODE, str(script)], input=json.dumps(saved), capture_output=True, text=True,
                                   encoding="utf-8", check=True)
        result = json.loads(completed.stdout)
        self.assertEqual(result["found"], ["economy", "performance"])
        self.assertEqual(result["legacy"], ["economy"])
        out = result["out"]
        self.assertEqual(out["basedOn"], "performance")
        self.assertEqual(out["roles"], saved["roles"])
        self.assertEqual(out["rules"], saved["rules"])
        self.assertEqual(sorted(out["presets"]), ["balanced", "economy"])
        self.assertEqual(out["presets"]["economy"]["roles"], saved["presets"]["economy"]["roles"])
        self.assertEqual(out["presets"]["economy"]["rules"], saved["presets"]["economy"]["rules"])
        self.assertTrue(out["presets"]["balanced"]["roles"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_page_reads_yaml_like_the_runner(self):
        page = TEMPLATE.read_text(encoding="utf-8")
        reader = page[page.index("const YAML_MAX_DEPTH"):page.index("function loadPlaybooks()")]
        cases = [
            runner.bundled_playbooks_path().read_text(encoding="utf-8"),
            "a:\n  - b: 1\n    c: {d: e, f: [1, 2.5, 'x # y']}\n  - plain # note\n",
            "- a\n- 'k: v': \"q\\u00e9\"\n  d: -1.5e3\n", "a: yes", "a: 0x10", "a: 1\na: 2", "a: {b: 1,}",
            "a:\n  b: 1\n   c: 2", "a: &x 1", "a: 'x'y", "  a: 1", "k: 1\n- x",
        ]
        script = self.root / "read.js"
        script.write_text(reader + "\nconst cases = JSON.parse(require('fs').readFileSync(0, 'utf8'))\n"
            "process.stdout.write(JSON.stringify(cases.map((c) => { try { return { ok: parsePlaybooksYaml(c) } } "
            "catch (e) { return { error: e.message } } })))\n", encoding="utf-8")
        completed = subprocess.run([NODE, str(script)], input=json.dumps(cases), capture_output=True, text=True,
                                   encoding="utf-8", check=True)
        for case, result in zip(cases, json.loads(completed.stdout)):
            try:
                expected = {"ok": json.loads(json.dumps(runner.parse_playbooks_yaml(case)))}
            except runner.PlanError as error:
                expected = {"error": str(error)}
            self.assertEqual(result, expected, case[:40])


if __name__ == "__main__":
    unittest.main()
