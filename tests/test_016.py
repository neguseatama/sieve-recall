"""Sieve Recall 0.1.0 — the command line interface.

What is fixed here:
  - Every subcommand answers through the same closed vocabulary, the exit
    codes 0 (ok), 1 (notice) and 2 (error), and the `error <word>` line.
  - A write that was masked and a read that saw `modified`, `missing` or
    `unverified` drift ride exit code 1.
  - An unknown option, an unknown subcommand and a missing subcommand
    answer `error invalid_option` with exit code 2.
  - The human-readable output never carries an unmasked secret.
  - The same input answers byte-identical JSON on repeated runs.

Conventions:
    - One database per run, written under a temporary directory.
    - No test measures time and compares it.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

CLI = [sys.executable, str(REPO / "sieve_recall.py")]


def run(args, env_extra=None):
    env = dict(os.environ)
    env.pop("PYTHONHASHSEED", None)
    env["PYTHONUTF8"] = "1"
    # the auto language reads LC_ALL and LANG, so pin it: the English
    # expectations below answer the same bytes on every machine, while
    # the tests that pass --lang or their own environment keep theirs
    env["LC_ALL"] = "C"
    if env_extra:
        env.update(env_extra)
    return subprocess.run(CLI + [str(a) for a in args], capture_output=True,
                          encoding="utf-8", env=env)


def jrun(args, env_extra=None):
    proc = run(list(args) + ["--json"], env_extra=env_extra)
    import json
    return proc, json.loads(proc.stdout)


class CliCase(unittest.TestCase):
    """One fresh database and one vault root per test."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")
        self.root = Path(self._td.name) / "vault"
        (self.root / "notes").mkdir(parents=True)

    def note(self, rel="notes/plan.md", body=b"plan body\n"):
        path = self.root.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return rel


class T01_BasicFlow(CliCase):
    """remember, recall, checkpoint, resume and the listings ride the CLI."""

    def test_remember_and_recall(self):
        proc, data = jrun([
            "remember", "proj-1", "goal", "Keep the parser single-pass",
            "The vault sizes stay small", "--db", self.db,
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(data["status"], "recorded")

    def test_default_actor_is_human(self):
        proc, data = jrun([
            "remember", "proj-1", "goal", "s", "r", "--db", self.db,
        ])
        self.assertEqual(data["review"], "confirmed")

    def test_as_ai_stays_proposed(self):
        proc, data = jrun([
            "remember", "proj-1", "goal", "s", "r", "--db", self.db,
            "--as", "ai",
        ])
        self.assertEqual(data["review"], "proposed")

    def test_checkpoint_and_resume(self):
        jrun(["remember", "proj-1", "goal", "s", "r", "--db", self.db])
        proc, data = jrun([
            "checkpoint", "proj-1", "day-1", "Parser done", "Wire the CLI",
            "--db", self.db, "--decision-ids", "1",
        ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(data["status"], "saved")
        proc, answer = jrun(["resume", "proj-1", "--db", self.db])
        self.assertEqual(answer["status"], "found")
        self.assertEqual(answer["checkpoint"]["session_label"], "day-1")
        self.assertEqual([item["id"] for item in answer["active_decisions"]],
                         [1])

    def test_checkpoints_and_entities(self):
        jrun(["remember", "proj-1", "goal", "s", "r", "--db", self.db])
        jrun(["checkpoint", "proj-1", "day-1", "state", "action",
              "--db", self.db])
        proc, data = jrun(["checkpoints", "--db", self.db])
        self.assertEqual(len(data["checkpoints"]), 1)
        proc, data = jrun(["entities", "--db", self.db])
        self.assertEqual(
            data,
            {"entities": [
                {"entity": "proj-1", "decisions": 1, "checkpoints": 1},
            ]},
        )


class T02_NoticeExitCode(CliCase):
    """A masked write and a drifted read ride exit code 1."""

    def test_masked_write_rides_one(self):
        token = "ghp_" + "A1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"
        proc, data = jrun([
            "remember", "proj-1", "caveat", f"Key is {token}", "r",
            "--db", self.db,
        ])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(data["redaction_count"], 1)
        self.assertNotIn(token, proc.stdout)

    def test_clean_write_rides_zero(self):
        proc, data = jrun([
            "remember", "proj-1", "goal", "s", "r", "--db", self.db,
        ])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(data["redaction_count"], 0)

    def _write_with_note(self):
        rel = self.note()
        jrun(["remember", "proj-1", "goal", "s", "r", "--db", self.db,
              "--root", str(self.root), "--note-rel-path", rel])

    def test_modified_drift_rides_one(self):
        self._write_with_note()
        path = self.root / "notes" / "plan.md"
        path.write_bytes(path.read_bytes() + b"extra\n")
        proc, data = jrun(["recall", "proj-1", "--db", self.db,
                           "--root", str(self.root)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(data["items"][0]["drift_status"], "modified")

    def test_missing_drift_rides_one(self):
        self._write_with_note()
        (self.root / "notes" / "plan.md").unlink()
        proc, data = jrun(["recall", "proj-1", "--db", self.db,
                           "--root", str(self.root)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(data["items"][0]["drift_status"], "missing")

    def test_unverified_read_rides_one(self):
        self._write_with_note()
        proc, data = jrun(["recall", "proj-1", "--db", self.db])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(data["items"][0]["drift_status"], "unverified")

    def test_fresh_read_rides_zero(self):
        self._write_with_note()
        proc, data = jrun(["recall", "proj-1", "--db", self.db,
                           "--root", str(self.root)])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(data["items"][0]["drift_status"], "fresh")

    def test_resume_with_drift_rides_one(self):
        self._write_with_note()
        jrun(["checkpoint", "proj-1", "day-1", "state", "action",
              "--db", self.db, "--root", str(self.root),
              "--prompt-note-path", "notes/plan.md"])
        path = self.root / "notes" / "plan.md"
        path.write_bytes(path.read_bytes() + b"extra\n")
        proc, data = jrun(["resume", "proj-1", "--db", self.db,
                           "--root", str(self.root)])
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(data["checkpoint"]["prompt_drift_status"],
                         "modified")


class T03_ErrorExitCodes(CliCase):
    """Refusals ride `error <word>` with exit code 2."""

    def _expect_word(self, args, word):
        proc = run(args + ["--db", self.db])
        self.assertEqual(proc.returncode, 2, (args, proc.stdout, proc.stderr))
        self.assertEqual(proc.stderr, f"error {word}\n")
        self.assertEqual(proc.stdout, "")
        return proc

    def test_invalid_category(self):
        self._expect_word(["remember", "proj-1", "opinion", "s", "r"],
                          "invalid_category")

    def test_invalid_entity(self):
        self._expect_word(["remember", "BAD", "goal", "s", "r"],
                          "invalid_entity")

    def test_invalid_actor(self):
        self._expect_word(["remember", "proj-1", "goal", "s", "r",
                           "--as", "robot"], "invalid_actor")

    def test_invalid_status(self):
        self._expect_word(["checkpoints", "--status", "draft"],
                          "invalid_status")

    def test_query_too_long(self):
        self._expect_word(["recall", "proj-1", "--query", "x" * 101],
                          "too_long")

    def test_unknown_option(self):
        self._expect_word(["recall", "proj-1", "--nonsense"], "invalid_option")

    def test_unknown_subcommand(self):
        self._expect_word(["bogus"], "invalid_option")

    def test_missing_subcommand(self):
        self._expect_word([], "invalid_option")

    def test_bad_lang_choice(self):
        self._expect_word(["entities", "--lang", "fr"], "invalid_option")

    def test_bad_decision_ids(self):
        self._expect_word(["checkpoint", "proj-1", "day-1", "state", "act",
                           "--decision-ids", "1,two"], "invalid_option")

    def test_error_word_without_json(self):
        proc = run(["remember", "proj-1", "opinion", "s", "r",
                    "--db", self.db])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error invalid_category\n")

    def test_missing_database_folder_is_created(self):
        nested = str(Path(self._td.name) / "deep" / "memory.db")
        proc, data = jrun(["entities", "--db", nested])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(data["entities"], [])


class T04_HumanOnlyThroughCli(CliCase):
    """The CLI writes as a human by default; --as ai stays refused."""

    def setUp(self):
        super().setUp()
        jrun(["remember", "proj-1", "goal", "s", "r", "--db", self.db])
        jrun(["checkpoint", "proj-1", "day-1", "state", "action",
              "--db", self.db])

    def test_confirm_defaults_to_human(self):
        proc, data = jrun(["confirm", "1", "--db", self.db])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(data["status"], "confirmed")

    def test_confirm_as_ai_is_refused(self):
        proc = run(["confirm", "1", "--db", self.db, "--as", "ai"])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error human_only\n")

    def test_forget_through_the_cli(self):
        proc, data = jrun(["forget", "1", "--db", self.db])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(data["status"], "forgotten")
        proc, data = jrun(["recall", "proj-1", "--db", self.db])
        self.assertEqual(data["total"], 0)

    def test_close_and_reopen_through_the_cli(self):
        proc, data = jrun(["close", "1", "--db", self.db])
        self.assertEqual(data["status"], "closed")
        proc, data = jrun(["resume", "proj-1", "--db", self.db])
        self.assertEqual(data["status"], "empty")
        proc, data = jrun(["reopen", "1", "--db", self.db])
        self.assertEqual(data["status"], "open")
        proc, data = jrun(["resume", "proj-1", "--db", self.db])
        self.assertEqual(data["status"], "found")

    def test_close_a_missing_id(self):
        proc = run(["close", "99", "--db", self.db])
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error not_found\n")


class T05_HumanOutput(CliCase):
    """The human-readable output stays short and never leaks a secret."""

    def test_remember_lines(self):
        proc = run(["remember", "proj-1", "goal", "s", "r", "--db", self.db])
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(
            proc.stdout,
            "decision 1 recorded\n"
            "review confirmed, masks 0, hidden removed 0\n",
        )

    def test_lang_ja_lines(self):
        proc = run(["remember", "proj-1", "goal", "s", "r", "--db", self.db,
                    "--lang", "ja"])
        self.assertIn("判断 1 を記録", proc.stdout)

    def test_lang_auto_follows_the_environment(self):
        proc = run(["remember", "proj-1", "goal", "s", "r", "--db", self.db],
                   env_extra={"LANG": "ja_JP.UTF-8", "LC_ALL": ""})
        self.assertIn("判断", proc.stdout)
        proc = run(["remember", "proj-1", "goal", "s2", "r2",
                    "--db", self.db],
                   env_extra={"LANG": "en_US.UTF-8", "LC_ALL": ""})
        self.assertIn("decision", proc.stdout)

    def test_recall_lines(self):
        jrun(["remember", "proj-1", "goal", "first decision", "r",
              "--db", self.db])
        proc = run(["recall", "proj-1", "--db", self.db])
        self.assertEqual(
            proc.stdout,
            "decisions 1\n"
            "#1 [goal/confirmed] drift:unlinked first decision\n",
        )

    def test_masked_secret_never_rides_the_human_output(self):
        token = "ghp_" + "A1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"
        run(["remember", "proj-1", "caveat", f"Key is {token}", "r",
             "--db", self.db])
        proc = run(["recall", "proj-1", "--db", self.db])
        self.assertNotIn(token, proc.stdout)
        self.assertIn("[REDACTED]", proc.stdout)

    def test_checkpoint_lines(self):
        jrun(["remember", "proj-1", "goal", "s", "r", "--db", self.db])
        proc = run(["checkpoint", "proj-1", "day-1", "state", "action",
                    "--db", self.db, "--decision-ids", "1"])
        self.assertEqual(
            proc.stdout,
            "checkpoint 1 saved\n"
            "masks 0, hidden removed 0\n",
        )
        proc = run(["checkpoint", "proj-1", "day-2", "state2", "action2",
                    "--db", self.db, "--lang", "ja"])
        self.assertEqual(
            proc.stdout,
            "チェックポイント 2 を保存\n"
            "マスク 0 件、隠し文字除去 0 件\n",
        )

    def test_confirm_forget_close_reopen_lines(self):
        jrun(["remember", "proj-1", "goal", "s", "r", "--db", self.db])
        jrun(["checkpoint", "proj-1", "day-1", "state", "action",
              "--db", self.db])
        proc = run(["confirm", "1", "--db", self.db])
        self.assertEqual(proc.stdout, "decision 1 confirmed\n")
        proc = run(["close", "1", "--db", self.db])
        self.assertEqual(proc.stdout, "checkpoint 1 closed\n")
        proc = run(["reopen", "1", "--db", self.db])
        self.assertEqual(proc.stdout, "checkpoint 1 open\n")
        proc = run(["forget", "1", "--db", self.db])
        self.assertEqual(proc.stdout, "decision 1 forgotten\n")
        proc = run(["close", "1", "--db", self.db, "--lang", "ja"])
        self.assertEqual(proc.stdout,
                         "チェックポイント 1 を closed に設定\n")

    def test_resume_lines_carry_the_notice(self):
        jrun(["checkpoint", "proj-1", "day-1", "state of the work",
              "next step", "--db", self.db])
        proc = run(["resume", "proj-1", "--db", self.db])
        self.assertIn("checkpoint 1 (session day-1, review confirmed)",
                      proc.stdout)
        self.assertIn("state: state of the work", proc.stdout)
        self.assertIn("notice:", proc.stdout)

    def test_resume_empty_lines(self):
        proc = run(["resume", "nothing-here", "--db", self.db])
        self.assertEqual(proc.stdout, "no open checkpoint\n")


class T06_JsonDeterminism(CliCase):
    """The same input answers byte-identical JSON on repeated runs."""

    SEQUENCE = [
        ["remember", "proj-1", "goal", "Keep the parser single-pass",
         "The vault sizes stay small"],
        ["remember", "proj-1", "implementation", "Store bodies in notes",
         "SQLite keeps only summaries"],
        ["remember", "proj-1", "context", "Override the parser",
         "The counts stay small", "--supersedes-id", "1"],
        ["checkpoint", "proj-1", "day-1", "Parser done", "Wire the CLI",
         "--decision-ids", "2,3"],
        ["resume", "proj-1"],
        ["recall", "proj-1"],
        ["confirm", "2"],
        ["checkpoints"],
        ["entities"],
    ]

    def _run_sequence(self):
        outputs = []
        import json
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "memory.db")
            for args in self.SEQUENCE:
                proc = run(args + ["--db", db, "--json"])
                self.assertEqual(proc.returncode in (0, 1), True,
                                 (args, proc.stderr))
                parsed = json.loads(proc.stdout)  # every answer is JSON
                outputs.append(proc.stdout.encode("utf-8"))
        return outputs

    def test_two_runs_answer_the_same_bytes(self):
        first = self._run_sequence()
        second = self._run_sequence()
        self.assertEqual(first, second)

    def test_every_answer_is_valid_json(self):
        import json
        with tempfile.TemporaryDirectory() as td:
            db = str(Path(td) / "memory.db")
            for args in self.SEQUENCE:
                proc = run(args + ["--db", db, "--json"])
                json.loads(proc.stdout)


if __name__ == "__main__":
    unittest.main()
