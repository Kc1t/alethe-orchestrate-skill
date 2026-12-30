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
CATALOG = TEMPLATE.with_name("providers.json")
spec = importlib.util.spec_from_file_location("editor_orchestrate", SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
NODE = shutil.which("node")
# Just enough DOM for the page's main script to load and render in Node.
DOM_STUB = r'''
const INPUT = JSON.parse(require('fs').readFileSync(0, 'utf8'))
class Element {
  constructor(tag) { this.tag = tag; this.children = []; this.attrs = {}; this.style = { setProperty() {} }; this.dataset = {}; this.textContent = ''; this.className = ''; this.classList = { add() {}, remove() {}, toggle() {}, contains: () => false } }
  append(...children) { this.children.push(...children.map((c) => (typeof c === 'string' ? Object.assign(new Element('#text'), { textContent: c }) : c))) }
  appendChild(child) { this.children.push(child); return child }
  prepend(...children) { this.children.unshift(...children) }
  replaceChildren(...children) { this.children = children }
  setAttribute(key, value) { this.attrs[key] = value }
  addEventListener() {}
  querySelector() { return new Element('found') }
  querySelectorAll() { return [] }
  getBoundingClientRect() { return { left: 0, top: 0, width: 1200, height: 800 } }
}
const byId = {}
const document = { body: new Element('body'), documentElement: new Element('html'), addEventListener() {}, querySelector: () => new Element('found'),
  createElement: (tag) => new Element(tag), createElementNS: (ns, tag) => new Element(tag), createTextNode: (text) => Object.assign(new Element('#text'), { textContent: text }),
  getElementById: (id) => (byId[id] = byId[id] ?? Object.assign(new Element(id), { textContent: INPUT.blocks[id] ?? '' })) }
const window = { addEventListener() {} }, location = { search: INPUT.search, hash: INPUT.hash }, history = { replaceState() {} }
const textOf = (node) => node.textContent + node.children.map(textOf).join('')
const find = (node, test) => [...(test(node) ? [node] : []), ...node.children.flatMap((child) => find(child, test))]
const pills = () => Object.fromEntries(find(document.getElementById('usage'), (n) => n.className.startsWith('usage-pill')).map((n) => [n.title.split(':')[0], { title: n.title, text: textOf(n), unread: n.className.includes('unread') }]))
const popover = () => {
  const root = find(document.getElementById('usage'), (n) => n.className === 'usage-popover')[0]
  const texts = (name) => find(root, (n) => n.className.split(' ').includes(name)).map(textOf)
  return { notes: texts('unread-note'), lines: texts('line'), selects: find(root, (n) => n.tag === 'select').map((n) => find(n, (o) => o.selected === true)[0]?.value) }
}
'''


class EditorTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="editor-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.policy = self.root / "policy.json"
        patcher = mock.patch.dict(os.environ, {
            "CODEX_HOME": str(self.root / "codex"),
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

    def run_page(self, probe, usage=None, playbooks=None, search="", fragment=""):
        main = TEMPLATE.read_text(encoding="utf-8").split("<script>\n")[-1].split("</script>")[0]
        script = self.root / "page.js"
        script.write_text(DOM_STUB + main + "\nprocess.stdout.write(JSON.stringify((() => {" + probe + "})()))\n", encoding="utf-8")
        catalog = re.search(r'id="provider-catalog">(.*?)</script>', TEMPLATE.read_text(encoding="utf-8"), re.S).group(1)
        blocks = {"provider-catalog": catalog,
                  "playbooks-yaml": playbooks or runner.bundled_playbooks_path().read_text(encoding="utf-8"),
                  "live-usage": json.dumps(usage or {}), "model-prices": "{}"}
        completed = subprocess.run([NODE, str(script)], input=json.dumps({"blocks": blocks, "search": search, "hash": fragment}),
                                   capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        return json.loads(completed.stdout)

    def reading(self, provider, age_minutes, **windows):
        now = dt.datetime.now(dt.timezone.utc)
        observed = (now - dt.timedelta(minutes=age_minutes)).isoformat()
        runner.save_usage(self.policy, {"provider": provider, "source": "fixture", "observedAt": observed, "windows": {
            name.lstrip("_"): {"usedPercent": used, "resetsAt": (now + dt.timedelta(hours=hours)).isoformat()}
            for name, (used, hours) in windows.items()}})
        return observed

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
        observed = self.reading("claude", 0, _5h=(26.4, 2), week=(69, 48.5))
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
        self.assertEqual(usage, {"claude": {"5h": 26, "week": 69, "reset": 49, "expires": None, "observedAt": observed}})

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

    def test_an_expired_window_is_left_out_of_the_page_usage_and_listed_as_expired(self):
        observed = self.reading("claude", 300, _5h=(90, -1), week=(40, 20))
        self.reading("codex", 300, _5h=(50, -1))
        code, out, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        _, usage, _ = self.blocks(self.policy.with_name(runner.EDITOR_FILE).read_text(encoding="utf-8"))
        self.assertEqual(usage["claude"], {"week": 40, "reset": 20, "expires": None, "observedAt": observed, "expired": ["5h"]})
        self.assertEqual(usage["codex"]["expired"], ["5h"])
        self.assertNotIn("5h", usage["codex"])
        self.assertEqual(json.loads(out)["liveUsage"], ["claude"])

    def test_an_expired_week_leaves_the_reset_of_a_month_that_still_runs(self):
        self.reading("codex", 300, week=(50, -1), month=(20, 12))
        code, _, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        _, usage, _ = self.blocks(self.policy.with_name(runner.EDITOR_FILE).read_text(encoding="utf-8"))
        self.assertEqual((usage["codex"]["month"], usage["codex"]["reset"]), (20, 12))

    def test_a_broken_usage_cache_is_reported_and_leaves_the_page_without_readings(self):
        self.policy.with_name(runner.USAGE_FILE).write_text("[]", encoding="utf-8")
        code, out, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        self.assertIn("must contain a providers object", json.loads(out)["usageError"])
        self.assertEqual(json.loads(out)["liveUsage"], [])
        self.assertEqual(self.blocks(self.policy.with_name(runner.EDITOR_FILE).read_text(encoding="utf-8"))[1], {})

    def test_a_failed_codex_refresh_reaches_the_page_and_the_summary_although_an_old_reading_exists(self):
        self.reading("codex", 300, week=(40, 20))
        reason = "no rate_limits in the newest Codex session files"
        payload = runner.usage_payload(self.policy)
        self.assertEqual(payload["providers"]["codex"]["refreshError"], reason)
        self.assertEqual(payload["providers"]["codex"]["windows"]["week"]["usedPercent"], 40)
        self.assertNotIn("refreshError", payload["providers"]["claude"])
        self.assertIn(f"refresh failed: {reason}", next(line for line in runner.usage_summary(payload) if "codex" in line))
        self.assertNotIn("refreshError", runner.usage_payload(self.policy, refresh=False)["providers"]["codex"])
        code, _, err = self.call("editor", "--no-open", "--policy", self.policy)
        self.assertEqual(code, 0, err)
        _, usage, _ = self.blocks(self.policy.with_name(runner.EDITOR_FILE).read_text(encoding="utf-8"))
        self.assertEqual(usage["codex"]["refreshError"], reason)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_export_keeps_every_section_the_editor_does_not_know(self):
        source = runner.bundled_playbooks_path().read_text(encoding="utf-8") + '''
team_notes:
  nested: [[1, 2], ["yes", []], [{a: [[]]}]]
  empty_map: {}
  empty_list: []
  "key: with colon": "yes"
  "a:b\\u2028c": 1
  "yes": 5h
  "1.0": "1.0"
  words: ["yes", "no", "null", "~", "5h", "1.0", "1e5", "0x10", "1_000", "ends:", "a b # c", "2026-01-01", "true", "[x]", "a\\u0085b\\u2028c\\u2029d"]
  items:
    - [a, [b, {}]]
    - {}
    - name: x
      "on": [[], {}]
  flags: {off_switch: false, ratio: 1.5, small: 1e-7}
"my section: v2": "null"
"no": [[]]
usage:
  owner: team
  window: 5h
prices: {note: "1.0"}
'''
        live = {"claude": {"week": 40, "reset": 20, "expires": None}}
        result = self.run_page("const text = toYaml(); return { text, again: parsePlaybooksYaml(text) }", usage=live, playbooks=source)
        before = runner.parse_playbooks_yaml(source)
        after = runner.parse_playbooks_yaml(result["text"])
        self.assertEqual(set(after), set(before))
        for key in before:
            self.assertEqual(after[key], before[key], key)
        self.assertEqual(result["again"], json.loads(json.dumps(after)))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_export_leaves_out_routes_the_user_emptied(self):
        source = runner.bundled_playbooks_path().read_text(encoding="utf-8") + "\nroutes:\n  router9: {carries: [claude]}\n"
        result = self.run_page("const kept = toYaml(); state.routes = {}; return [kept, toYaml()]", playbooks=source)
        self.assertIn("routes", runner.parse_playbooks_yaml(result[0]))
        self.assertNotIn("routes", runner.parse_playbooks_yaml(result[1]))

    PROBE = '''return {
      key: usageKey(), low: lowProviders(), spare: spareProviders(), pills: pills(),
      loads: Object.fromEntries(state.providers.map((p) => [p, mainLoad(p)])),
      values: Object.fromEntries(state.providers.map((p) => [p, windowsOf(p).map((w) => usageOf(p, w.id)).filter((v) => v !== null)])),
      above: [evalToken('claude-above:0', context()), evalToken('claude-week-above:0', context())],
    }'''

    @unittest.skipUnless(NODE, "node is not installed")
    def test_now_without_live_usage_shows_no_quota_for_any_provider(self):
        result = self.run_page(self.PROBE)
        self.assertEqual(result["key"], "now")
        self.assertTrue(result["loads"])
        self.assertEqual(set(result["loads"].values()), {None})
        self.assertEqual([value for values in result["values"].values() for value in values], [])
        self.assertEqual((result["low"], result["spare"], result["above"]), ([], [], [False, False]))
        self.assertEqual(result["pills"]["Claude"], {"title": "Claude: no quota reading", "text": "–", "unread": True})

    @unittest.skipUnless(NODE, "node is not installed")
    def test_now_shows_only_the_read_provider_and_how_old_its_reading_is(self):
        observed = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5, minutes=1)).isoformat()
        result = self.run_page(self.PROBE, usage={"claude": {"week": 85, "reset": 20, "expires": None, "observedAt": observed}})
        self.assertEqual(result["values"], {provider: [85] if provider == "claude" else [] for provider in result["loads"]})
        self.assertEqual(result["low"], ["claude"])
        self.assertEqual(result["pills"]["Claude"], {"title": "Claude: 5h no reading, week 85%, read 5h ago", "text": "85%5h ago", "unread": False})
        self.assertEqual(result["pills"]["Codex"]["text"], "–")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_popover_says_why_a_window_has_no_value(self):
        observed = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=5, minutes=1)).isoformat()
        live = {"codex": {"week": 40, "reset": None, "expires": None, "observedAt": observed, "expired": ["5h"],
                          "refreshError": "no rate_limits"}}
        probe = "return popover()"
        codex = self.run_page(probe, usage=live, search="?usage=codex")
        self.assertEqual(codex["notes"], ["Read 5h ago. 5h reset after that reading, so its use now is unknown. Could not refresh: no rate_limits."])
        self.assertEqual(codex["lines"], ["5h–", "week40%", "month–"])
        self.assertEqual(codex["selects"][0], "unknown")
        self.assertEqual(self.run_page(probe, usage=live, search="?usage=claude")["notes"], ["No quota reading."])
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        fresh = self.run_page(probe, usage={"claude": {"week": 40, "observedAt": now, "expired": None}}, search="?usage=claude")
        self.assertEqual(fresh["notes"], ["Read just now."])
        plenty = self.run_page("return [popover(), pills()]", usage=live, search="?usage=codex", fragment="#/all/plenty/////")
        self.assertEqual(plenty[0]["notes"], ["Simulated values, not a quota reading."])
        self.assertTrue(plenty[1]["Codex"]["unread"])
        self.assertTrue(plenty[1]["Codex"]["title"].endswith(". Simulated, not a quota reading"))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_dragging_an_unread_window_simulates_a_custom_scenario(self):
        result = self.run_page('''
          const range = find(document.getElementById('usage'), (n) => n.type === 'range')[0]
          range.value = '90'
          range.onchange()
          return { key: usageKey(), value: usageOf('claude', '5h'), notes: popover().notes }
        ''', search="?usage=claude")
        self.assertEqual(result, {"key": "custom", "value": 90, "notes": ["Simulated values, not a quota reading."]})

    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_simulated_plan_end_is_custom_and_presets_keep_the_plan_dates_of_the_file(self):
        source = runner.bundled_playbooks_path().read_text(encoding="utf-8").replace(
            "planEnds: {}", "planEnds: {codex: \"2999-01-01\"}", 1)
        result = self.run_page('''
          const press = (label) => find(document.getElementById('usage'), (n) => n.textContent === label && n.onclick)[0].onclick()
          const seen = [[usageKey(), expiresOf('codex')]]
          press('now')
          seen.push([usageKey(), expiresOf('codex') > 2])
          find(document.getElementById('usage'), (n) => n.tag === 'select')[1].value = 'renews'
          const plan = find(document.getElementById('usage'), (n) => n.tag === 'select')[1]
          plan.onchange()
          return [...seen, [usageKey(), expiresOf('codex')], popover().notes]
        ''', playbooks=source, search="?usage=codex", fragment="#/all/codex-ending/////")
        self.assertEqual(result, [["codex-ending", 2], ["now", True], ["custom", None], ["Simulated values, not a quota reading."]])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_plan_end_date_does_not_turn_now_into_a_custom_scenario(self):
        source = runner.bundled_playbooks_path().read_text(encoding="utf-8").replace(
            "planEnds: {}", "planEnds: {claude: \"2999-01-01\"}", 1)
        result = self.run_page("return [usageKey(), expiresOf('claude') > 0]", playbooks=source)
        self.assertEqual(result, ["now", True])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_page_builds_every_provider_and_window_from_the_catalog(self):
        page = self.run_page("return { providers: PROVIDERS, stale: USAGE_STALE_MINUTES }")
        self.assertEqual(page["stale"], runner.USAGE_STALE_MINUTES)
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))["providers"]
        self.assertEqual(list(page["providers"]), list(catalog))
        for provider, entry in catalog.items():
            self.assertEqual({key: page["providers"][provider][key] for key in entry}, entry, provider)

    @unittest.skipUnless(NODE, "node is not installed")
    def test_every_catalog_provider_has_a_mark_even_without_an_official_one(self):
        result = self.run_page("delete MARKS.kiro; fillMarks(); return Object.keys(PROVIDERS).filter((id) => !MARKS[id])")
        self.assertEqual(result, [])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_an_alias_condition_resolves_to_its_window(self):
        source = runner.bundled_playbooks_path().read_text(encoding="utf-8").replace("providers: [claude, codex]", "providers: [claude, agy, opencode]", 1)
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        live = {"agy": {"5h": 85, "observedAt": now}, "opencode": {"month": 60, "observedAt": now}}
        result = self.run_page("""return {
          above: ['agy-gemini-above:80', 'agy-5h-above:80', 'opencode-credits-above:50', 'opencode-week-above:50', 'agy-nope-above:0']
            .map((token) => evalToken(token, context())),
          labels: [condLabel('agy-gemini-above:80'), condShort('claude-opus-above:50')],
        }""", usage=live, playbooks=source)
        self.assertEqual(result["above"], [True, True, True, False, False])
        self.assertEqual(result["labels"], ["Antigravity 5h over 80%", "Opus > 50%"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_condition_suggestions_follow_the_windows_of_the_active_providers(self):
        result = self.run_page("state.providers = ['claude', 'agy']; return conditionList().filter((c) => c.includes('-above:') && !/^(price|spent)-/.test(c))")
        self.assertEqual(result, ["claude-opus-above:50", "claude-5h-above:80", "claude-week-above:80", "claude-opus-above:80",
                                  "agy-5h-above:80", "agy-week-above:80", "agy-argon-above:80"])

    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_routing_section_is_exported_unchanged(self):
        source = runner.bundled_playbooks_path().read_text(encoding="utf-8") + """
routing:
  basedOn: economy
  roles: [{name: handyman, agent: opencode, model: opencode-go/glm-5.3, effort: default, readOnly: true}]
  rules:
    - when: {efforts: [light]}
      onlyIf: [{agent: claude, window: opus, below: 50}]
      role: handyman
  presets:
    unknown: {roles: [], rules: []}
"""
        text = self.run_page("return toYaml()", playbooks=source)
        saved = lambda value: json.dumps(runner.parse_playbooks_yaml(value)["routing"])
        self.assertEqual(saved(text), saved(source))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_sidebar_has_no_routing_group(self):
        result = self.run_page("""return { groups: find(document.getElementById('sidebar'), (n) => n.className === 'group-title').map(textOf),
          count: document.getElementById('pbCount').textContent }""")
        self.assertEqual(len(result["groups"]), 2)
        self.assertEqual(result["groups"][0], "strategies")
        self.assertTrue(result["groups"][1].startswith("providers"))
        playbooks = runner.parse_playbooks_yaml(runner.bundled_playbooks_path().read_text(encoding="utf-8"))["playbooks"]
        self.assertEqual(result["count"], str(len(playbooks)))

    @unittest.skipUnless(NODE, "node is not installed")
    def test_a_file_that_cannot_be_read_still_renders_the_page_without_playbooks(self):
        result = self.run_page("return [document.getElementById('wfTitle').textContent, toYaml().includes('routing')]",
                               playbooks="playbooks: [oops", search="?details")
        self.assertEqual(result, ["No playbooks", False])


if __name__ == "__main__":
    unittest.main()
