"""The lead's own spend comes from its Claude transcript as a labelled estimate, never a guess."""
import contextlib
import importlib.util
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills/alethe" / "scripts" / "orchestrate.py"
spec = importlib.util.spec_from_file_location("lead_spend_orchestrate", SCRIPT)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

CREATED = "2026-12-03T12:00:00+00:00"
FINISHED = "2026-12-03T12:30:00+00:00"
MARKED = "2026-12-03T12:35:00+00:00"
CLAUDE_LEAD = {"provider": "claude", "model": None, "effort": None, "source": "environment"}


class LeadSpendTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="lead-spend-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        previous_cwd = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous_cwd)
        self.policy = self.root / "policy.json"
        self.home = self.root / "orchestrations"
        patcher = mock.patch.dict(os.environ, {
            "CODEX_HOME": str(self.root / "codex"),
            "ALETHE_ORCHESTRATE_POLICY": str(self.policy),
            "ALETHE_ORCHESTRATE_HOME": str(self.home),
            "ALETHE_ORCHESTRATE_PLAYBOOKS": str(self.root / "alethe-playbooks.yaml"),
            "CLAUDE_CONFIG_DIR": str(self.root / "claude"),
            "CLAUDECODE": "",
            "CLAUDE_CODE_SESSION_ID": "",
        })
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = runner.main([str(arg) for arg in args])
        return code, out.getvalue(), err.getvalue()

    def response(self, identity="a", model="claude-opus-5-5", stamp="2026-12-03T12:10:00Z",
                 input_tokens=1000000, output_tokens=100000, **fields):
        return {"type": "assistant", "timestamp": stamp, **fields,
                "message": {"id": identity, "model": model, "usage": {
                    "input_tokens": input_tokens, "output_tokens": output_tokens,
                    "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}

    def claude_transcript(self, session, events=()):
        folder = runner.claude_project_folder(Path.cwd())
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (session + ".jsonl")
        with path.open("a", encoding="utf-8") as handle:
            for event in events:
                handle.write((event if isinstance(event, str) else json.dumps(event)).rstrip("\n") + "\n")
        return path

    def orchestration(self, lead, created=CREATED, finished=FINISHED, marked=MARKED,
                      notes=(("change", "2026-12-03T12:25:00+00:00", "switched the model"),)):
        self.home.mkdir(parents=True, exist_ok=True)
        folder = self.home / "20261203-120000-fixture"
        folder.mkdir()
        runner.atomic_write_json(folder / runner.ORCHESTRATION_FILE, {
            "version": 1, "title": "Fixture", "playbook": None, "why": None,
            "lead": lead, "createdAt": created})
        run = folder / "01-build"
        (run / "workers/w-1").mkdir(parents=True)
        runner.atomic_write_json(run / "state.json", {
            "version": 1, "runId": "fixture", "status": "done", "strategy": "economy",
            "startedAt": created, "finishedAt": finished,
            "workers": {"w-1": {"id": "w-1", "provider": "codex", "status": "succeeded"}}})
        runner.atomic_write_json(run / "plan.json", {"workers": [{"id": "w-1", "provider": "codex"}]})
        runner.atomic_write_json(run / "workers/w-1/outcome.json", {
            "provider": "codex", "status": "succeeded", "durationSeconds": 5,
            "metrics": {"usage": {"inputTokens": 1000, "cacheReadTokens": 0, "cacheWriteTokens": 0,
                                  "outputTokens": 100}, "totalCostUsd": 0.05}})
        if marked:
            runner.atomic_write_json(run / "workers/w-1/mark.json", {
                "worker": "w-1", "mark": "used", "why": None, "markedAt": marked})
        if notes:
            with (folder / runner.JOURNAL_FILE).open("a", encoding="utf-8") as handle:
                for kind, at, text in notes:
                    handle.write(json.dumps({"at": at, "kind": kind, "text": text}) + "\n")
        return folder

    def override_prices(self, models):
        self.policy.parent.mkdir(parents=True, exist_ok=True)
        self.policy.with_name(runner.USER_PRICES_FILE).write_text(
            json.dumps({"models": models, "billing": {}}), encoding="utf-8")

    def test_only_in_window_lead_events_are_deduped_and_priced(self):
        self.override_prices({
            "claude/claude-opus-5-5": {"input": 10, "output": 50, "asOf": "2026-12-01",
                                      "source": "https://example.test/prices"},
            "claude/claude-haiku-5-5": {"input": 1, "output": 5, "asOf": "2026-12-01",
                                        "source": "https://example.test/prices"},
        })
        folder = self.orchestration(CLAUDE_LEAD)
        events = [
            self.response("early", stamp="2026-12-03T11:00:00Z"),
            self.response("a", stamp="2026-12-03T12:10:00Z"),
            self.response("a", stamp="2026-12-03T12:11:00Z"),
            self.response("b", model="claude-haiku-5-5", stamp="2026-12-03T12:20:00Z"),
            self.response("side", isSidechain=True, stamp="2026-12-03T12:12:00Z"),
            self.response("c", stamp="2026-12-03T12:33:00Z"),
            self.response("late", stamp="2026-12-03T12:40:00Z"),
            {key: value for key, value in self.response("nostamp").items() if key != "timestamp"},
            "{not json}",
        ]
        transcript = self.claude_transcript("lead-session", events)
        sub = transcript.parent / transcript.stem / "subagents/agent-side.jsonl"
        sub.parent.mkdir(parents=True)
        sub.write_text(json.dumps(self.response("sub", stamp="2026-12-03T12:15:00Z")) + "\n", encoding="utf-8")
        report = runner.build_report([folder / "01-build"], folder, transcript)
        spend = report["leadSpend"]
        self.assertEqual(spend["status"], "recorded")
        self.assertEqual(spend["transcript"], str(transcript))
        self.assertEqual(spend["window"], {"start": CREATED, "end": MARKED})
        models = spend["models"]
        self.assertEqual(models["claude-opus-5-5"]["responses"], 2)
        self.assertEqual(models["claude-opus-5-5"]["listPriceEstimateUsd"], 30.0)
        self.assertEqual(models["claude-opus-5-5"]["priceKey"], "claude/claude-opus-5-5")
        self.assertEqual(models["claude-haiku-5-5"]["listPriceEstimateUsd"], 1.5)
        self.assertEqual(spend["total"]["responses"], 3)
        self.assertEqual(spend["total"]["listPriceEstimateUsd"], 31.5)
        self.assertEqual(report["totals"]["leadEstimatedCostUsd"], 31.5)
        self.assertEqual(report["totals"]["combinedEstimatedCostUsd"], 31.55)
        start = runner.local_time(CREATED).strftime("%H:%M")
        end = runner.local_time(MARKED).strftime("%H:%M")
        markdown = runner.render_markdown(report)
        self.assertIn("Lead: claude planned the waves and wrote the prompts\n"
                      "Lead spend: ~$31.50 at list price, 3 responses, claude-haiku-5-5 and claude-opus-5-5, "
                      f"from the Claude transcript ({start} to {end}); workers ~$0.05; together ~$31.55.",
                      markdown)
        self.assertIn("; lead ~$31.50 est.", runner.render_status(report))

    def test_unpriced_lead_model_keeps_the_count_and_says_cost_unknown(self):
        folder = self.orchestration(CLAUDE_LEAD)
        transcript = self.claude_transcript("lead-session", [self.response("unpriced", model="claude-unpriced-9")])
        report = runner.build_report([folder / "01-build"], folder, transcript)
        spend = report["leadSpend"]
        self.assertEqual(spend["status"], "recorded")
        self.assertIsNone(spend["models"]["claude-unpriced-9"]["priceKey"])
        self.assertIsNone(spend["models"]["claude-unpriced-9"]["listPriceEstimateUsd"])
        self.assertEqual(spend["total"]["responses"], 1)
        self.assertIsNone(spend["total"]["listPriceEstimateUsd"])
        self.assertIsNone(report["totals"]["leadEstimatedCostUsd"])
        self.assertIsNone(report["totals"]["combinedEstimatedCostUsd"])
        self.assertIn("Lead spend: cost unknown, 1 response", runner.render_markdown(report))
        self.assertNotIn("lead ~$", runner.render_status(report))

    def test_missing_transcript_is_stated_never_zeroed(self):
        folder = self.orchestration(CLAUDE_LEAD)
        report = runner.build_report([folder / "01-build"], folder)
        spend = report["leadSpend"]
        self.assertEqual(spend["status"], "no-transcript")
        self.assertIsNone(spend["transcript"])
        self.assertEqual(spend["models"], {})
        self.assertIsNone(spend["total"]["listPriceEstimateUsd"])
        self.assertIsNone(report["totals"]["leadEstimatedCostUsd"])
        self.assertIsNone(report["totals"]["combinedEstimatedCostUsd"])
        self.assertIn("Lead spend: not recorded (no Claude transcript for this orchestration; "
                      "pass --session ID or --transcript PATH).", runner.render_markdown(report))
        self.assertNotIn("lead ~$", runner.render_status(report))

    def test_non_claude_leads_are_named_not_priced(self):
        folder = self.orchestration({"provider": "codex", "model": "gpt-5.5", "effort": None, "source": "flag"})
        report = runner.build_report([folder / "01-build"], folder)
        spend = report["leadSpend"]
        self.assertEqual(spend["status"], "unsupported")
        self.assertEqual(spend["provider"], "codex")
        self.assertIsNone(report["totals"]["leadEstimatedCostUsd"])
        self.assertIn("Lead spend: not read for codex leads.", runner.render_markdown(report))
        self.assertNotIn("lead ~$", runner.render_status(report))
        # A transcript the user names is still read, whoever led the orchestration.
        transcript = self.claude_transcript("lead-session", [self.response("a")])
        report = runner.build_report([folder / "01-build"], folder, transcript)
        self.assertEqual(report["leadSpend"]["status"], "recorded")

    def test_report_without_a_lead_omits_the_spend_line(self):
        folder = self.orchestration(None)
        report = runner.build_report([folder / "01-build"], folder)
        self.assertEqual(report["leadSpend"]["status"], "unknown-lead")
        self.assertIsNone(report["lead"])
        markdown = runner.render_markdown(report)
        self.assertNotIn("Lead spend:", markdown)
        self.assertNotIn("lead ~$", runner.render_status(report))

    def test_new_records_the_claude_code_session_and_its_transcript(self):
        transcript = self.claude_transcript("01a4-session", [self.response("a")])
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "01a4-session"}):
            payload = json.loads(self.call("new", "Recorded lead")[1])
        meta = runner.orchestration_meta(Path(payload["folder"]))
        self.assertEqual(meta["lead"]["provider"], "claude")
        self.assertEqual(meta["lead"]["session"], "01a4-session")
        self.assertEqual(meta["lead"]["transcript"], str(transcript))
        # A session id whose transcript is not on disk yet keeps the id but no path.
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "no-file"}):
            payload = json.loads(self.call("new", "No transcript yet")[1])
        meta = runner.orchestration_meta(Path(payload["folder"]))
        self.assertEqual(meta["lead"]["session"], "no-file")
        self.assertNotIn("transcript", meta["lead"])
        # A path-like session id records nothing, the way session_transcript refuses it.
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "../escape"}):
            payload = json.loads(self.call("new", "Odd session id")[1])
        meta = runner.orchestration_meta(Path(payload["folder"]))
        self.assertNotIn("session", meta["lead"])
        # Another provider's lead is never recorded, even inside Claude Code.
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "01a4-session"}):
            payload = json.loads(self.call("new", "Codex led", "--lead", "codex:gpt-5.5")[1])
        meta = runner.orchestration_meta(Path(payload["folder"]))
        self.assertNotIn("session", meta["lead"])

    def test_report_and_status_read_the_lead_from_flags_or_the_meta(self):
        self.override_prices({"claude/claude-opus-5-5": {"input": 10, "output": 50, "asOf": "2026-12-01",
                                                        "source": "https://example.test/prices"}})
        folder = self.orchestration(CLAUDE_LEAD)
        transcript = self.claude_transcript("01a4-session", [self.response("a")])
        code, out, err = self.call("report", str(folder), "--session", "01a4-session")
        self.assertEqual(code, 0, err)
        self.assertIn("Lead spend: ~$15.00 at list price, 1 response, claude-opus-5-5", out)
        code, out, err = self.call("status", str(folder), "--session", "01a4-session")
        self.assertEqual(code, 0, err)
        self.assertIn("; lead ~$15.00 est.", out)
        code, out, err = self.call("report", str(folder), "--session", "01a4-session", "--format", "json")
        self.assertEqual(json.loads(out)["leadSpend"]["transcript"], str(transcript))
        # A transcript recorded in orchestration.json needs no flag.
        meta = runner.orchestration_meta(folder)
        meta["lead"]["transcript"] = str(transcript)
        runner.atomic_write_json(folder / runner.ORCHESTRATION_FILE, meta)
        code, out, err = self.call("report", str(folder))
        self.assertEqual(code, 0, err)
        self.assertIn("Lead spend: ~$15.00", out)


if __name__ == "__main__":
    unittest.main()
