import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SETUP = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(SETUP / "scripts"), str(SETUP / "patches")]

import active_facts_patch
import claude_cli
import harvest_session
import kb_common
import kb_health
import redact
import transcript_index
import vault_harvester
import vault_reindex


class ClaudeCliTest(unittest.TestCase):
    def test_run(self):
        schema = {"type": "object"}
        cases = [
            ("returns stripped text", {"result": " ok "}, None, "ok"),
            ("returns structured output", {"result": "x", "structured_output": {"a": 1}}, schema, {"a": 1}),
            ("cli error raises", {"is_error": True, "result": "usage limit reached"}, None, None),
            ("empty reply raises", {"result": ""}, None, None),
            ("missing structured output raises", {"result": "{}"}, schema, None),
        ]
        for name, reply, given_schema, want in cases:
            done = subprocess.CompletedProcess([], 0, stdout=json.dumps(reply), stderr="")
            with self.subTest(name), mock.patch.object(claude_cli.subprocess, "run", return_value=done):
                if want is None:
                    self.assertRaises(kb_common.LLMError, claude_cli.run, "p", schema=given_schema)
                else:
                    self.assertEqual(claude_cli.run("p", schema=given_schema), want)

    def test_subscription_env(self):
        cases = [
            ("api key is dropped", "ANTHROPIC_API_KEY", False),
            ("endpoint override is dropped", "ANTHROPIC_BASE_URL", False),
            ("unrelated variable is kept", "KB_VAULT_PATH", True),
        ]
        for name, var, want in cases:
            with self.subTest(name), mock.patch.dict(os.environ, {var: "v"}):
                self.assertEqual(var in claude_cli.subscription_env(), want)


class SampleTurnsTest(unittest.TestCase):
    def test_sample_turns(self):
        turns = [("user", f"turn-{i:03d} " + "x" * 500) for i in range(200)]
        cases = [
            ("short session is kept whole", turns[:3], 48000, ["turn-000", "turn-001", "turn-002"]),
            ("long session keeps first and last", turns, 5000, ["turn-000", "turn-199"]),
        ]
        for name, given, budget, want in cases:
            with self.subTest(name):
                got = kb_common.sample_turns(given, budget)
                self.assertLessEqual(len(got), budget)
                for marker in want:
                    self.assertIn(marker, got)


class IngestTest(unittest.TestCase):
    def test_bookmarking(self):
        cases = [
            ("nothing vault-worthy is bookmarked", "[]", 0, True),
            ("LLM outage leaves session unprocessed", kb_common.LLMError("expired"), 1, False),
            ("unparseable reply leaves session unprocessed", "not json", 1, False),
        ]
        for name, reply, want_rc, want_marked in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                transcript = Path(tmp) / "s.jsonl"
                transcript.write_text("".join(
                    json.dumps({"type": r, "sessionId": "sid", "message": {"role": r, "content": "hi"}}) + "\n"
                    for r in ("user", "assistant")))
                fake = mock.MagicMock()
                fake.build_indices_and_constraints = mock.AsyncMock()
                fake.close = mock.AsyncMock()
                chat = mock.Mock(side_effect=reply) if isinstance(reply, Exception) else mock.Mock(return_value=reply)
                with mock.patch.object(harvest_session, "STATE_DIR", Path(tmp)), \
                        mock.patch.object(harvest_session, "STATE_FILE", Path(tmp) / "processed.txt"), \
                        mock.patch.object(kb_common, "chat", chat), \
                        mock.patch.object(kb_health, "record_failure"), \
                        mock.patch.object(kb_health, "record_ok"), \
                        mock.patch.object(kb_common, "build_graphiti_client", return_value=fake), \
                        mock.patch.dict(os.environ, {"KB_VAULT_PATH": tmp}), \
                        mock.patch.object(sys, "argv", ["x", str(transcript)]):
                    self.assertEqual(harvest_session.main(), want_rc)
                    self.assertEqual("sid" in harvest_session.load_processed(), want_marked)


class SessionStartHookTest(unittest.TestCase):
    def test_warnings(self):
        cases = [
            ("healthy prints the briefing as is", None, None),
            ("failed harvest warns", "usage limit reached", "usage limit reached"),
            ("rejected login says how to fix it", "HTTP 401", "log in again"),
        ]
        for name, error, want in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as home:
                state = Path(home) / ".claude/graphiti/state"
                (state / "briefings").mkdir(parents=True)
                briefing = 'line "one"\n\tC:\\path\n'
                (state / "briefings/proj.md").write_text(briefing)
                if error:
                    kb_health.record_failure(error, state)
                out = subprocess.run(["sh", str(SETUP / "scripts/hook-session-start.sh")], text=True,
                                     input=json.dumps({"cwd": f"{home}/proj"}), capture_output=True,
                                     env={"HOME": home, "PATH": os.environ["PATH"]}).stdout
                if want is None:
                    self.assertEqual(out, briefing)
                    continue
                got = json.loads(out)
                self.assertIn(want, got["systemMessage"])
                self.assertIn(briefing, got["hookSpecificOutput"]["additionalContext"])


class ReindexTest(unittest.TestCase):
    def test_old_episode_survives_failed_add(self):
        cases = [
            ("failed add keeps the old episode", RuntimeError("401"), "failed", 0),
            ("successful add removes the old episode", None, "indexed", 1),
        ]
        for name, error, want, want_deletes in cases:
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                page = Path(tmp) / "p.md"
                page.write_text("body")
                g = mock.MagicMock()
                g.add_episode = mock.AsyncMock(side_effect=error, return_value=mock.Mock(nodes=[], edges=[]))
                delete = mock.AsyncMock()
                with mock.patch.dict(os.environ, {"KB_VAULT_PATH": tmp}), \
                        mock.patch.object(vault_reindex, "_find_existing_episode",
                                          mock.AsyncMock(return_value={"uuid": "u", "source_description": "old"})), \
                        mock.patch.object(vault_reindex, "_delete_episode", delete):
                    self.assertEqual(asyncio.run(vault_reindex.index_file(g, "g", page)), want)
                    self.assertEqual(delete.await_count, want_deletes)


class DeleteEpisodeTest(unittest.TestCase):
    def test_invalidation_only_when_source_is_gone(self):
        cases = [
            ("rewritten page keeps facts valid", False),
            ("removed page invalidates orphaned facts", True),
        ]
        for name, gone in cases:
            with self.subTest(name):
                session = mock.AsyncMock()
                g = mock.MagicMock()
                g.driver.session.return_value.__aenter__.return_value = session
                asyncio.run(vault_reindex._delete_episode(g, "g", "u", source_gone=gone))
                self.assertEqual(session.run.await_args_list[0].args[1]["gone"], gone)


class RedactTest(unittest.TestCase):
    def test_redact(self):
        # Assembled at run time so this file holds nothing a secret scanner would flag.
        aws, gh = "AKIA" + "Q" * 16, "ghp_" + "a1" * 18
        cases = [
            ("aws access key id", f"id is {aws}.", aws),
            ("github token", f"use {gh} here", gh),
            ("jwt", "t=eyJ" + "a" * 20 + "." + "b" * 20 + "." + "c" * 20, "b" * 20),
            ("assignment", 'API_KEY="a8f3k2m9q7w1x5z0"', "a8f3k2m9q7w1x5z0"),
            ("url password", "bolt://neo4j:hunter2pw@host", "hunter2pw"),
            ("private key", "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----", "MIIabc"),
            ("function call is kept", "token = load_token_v2_from_disk()", None),
            ("variable reference is kept", "password=$NEO4J_PASSWORD", None),
            ("prose is kept", "the token expires in 30 days", None),
        ]
        for name, given, secret in cases:
            with self.subTest(name):
                got = redact.redact(given)
                if secret is None:
                    self.assertEqual(got, given)
                else:
                    self.assertNotIn(secret, got)


class TranscriptFilterTest(unittest.TestCase):
    def test_parse_jsonl(self):
        aws = "AKIA" + "Q" * 16
        rows = [
            ("assistant", [{"type": "tool_use", "id": "m1", "name": "mcp__graphiti-kb__search_memory_facts", "input": {}}]),
            ("user", [{"type": "tool_result", "tool_use_id": "m1", "content": "OLDFACT"}]),
            ("user", [{"type": "tool_result", "tool_use_id": "r1", "content": "Found 2 facts from prior sessions. RELAYED"}]),
            ("user", "<system-reminder>INJECTED</system-reminder>real question"),
            ("user", [{"type": "tool_result", "tool_use_id": "r2", "content": "x" * 1190 + " " + aws}]),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "s.jsonl"
            path.write_text("".join(json.dumps({"type": r, "sessionId": "s", "message": {"role": r, "content": c}}) + "\n"
                                    for r, c in rows))
            text = " ".join(t[1] for t in harvest_session.parse_jsonl(path)[2])
        cases = [
            ("memory search result is dropped", "OLDFACT", False),
            ("relayed memory result is dropped", "RELAYED", False),
            ("system reminder is dropped", "INJECTED", False),
            ("secret cut by truncation is still redacted", aws[:8], False),
            ("real user text is kept", "real question", True),
        ]
        for name, needle, want in cases:
            with self.subTest(name):
                self.assertEqual(needle in text, want)


class TranscriptIndexTest(unittest.TestCase):
    def test_sync_and_search(self):
        aws = "AKIA" + "Q" * 16

        def session(root, text):
            path = Path(root) / "proj/s1.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"type": "user", "sessionId": "s1", "cwd": "/w/payments", "timestamp":
                                        "2026-01-02T00:00:00Z", "message": {"role": "user", "content": text}}) + "\n")
            return path

        with tempfile.TemporaryDirectory() as tmp:
            live = session(f"{tmp}/live", f"the gateway timeout was raised, key {aws}")
            conn = transcript_index.connect(Path(tmp) / "t.db")
            transcript_index.sync(conn, (Path(tmp) / "live",))
            cases = [
                ("finds by stemmed word", lambda: None, "timeouts", None, 1),
                ("project filter excludes others", lambda: None, "timeout", "other", 0),
                ("secret is not indexed", lambda: None, aws, None, 0),
                ("stopwords only returns nothing", lambda: None, "what was the", None, 0),
                ("a shorter copy does not replace the index", lambda: session(f"{tmp}/live", "x"), "gateway", None, 1),
                ("deleted transcript stays searchable", live.unlink, "gateway", None, 1),
            ]
            for name, change, query, project, want in cases:
                with self.subTest(name):
                    change()
                    transcript_index.sync(conn, (Path(tmp) / "live",))
                    self.assertEqual(len(transcript_index.search(conn, query, project=project)), want)
            conn.close()


class ActiveFactsPatchTest(unittest.TestCase):
    def test_patch(self):
        code = "x\n" + active_facts_patch.ANCHOR + "y\n"
        once = active_facts_patch.patch(code)
        cases = [
            ("inserts the filter", code, once),
            ("is idempotent", once, once),
        ]
        for name, given, want in cases:
            with self.subTest(name):
                self.assertEqual(active_facts_patch.patch(given), want)
                self.assertIn(active_facts_patch.MARKER, want)
        with self.subTest("missing anchor raises"):
            self.assertRaises(ValueError, active_facts_patch.patch, "nothing here")


if __name__ == "__main__":
    unittest.main()
