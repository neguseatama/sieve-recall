"""Sieve Recall 0.3.0 — `audit_drift` and the `audit` command.

What is fixed here:
  - `audit_drift` walks every record of both tables and answers
    `counts` (all five drift states), `records` (the number of the
    records) and `items` (the records that carry a note link, ascending
    by id, decisions before checkpoints at the same id).
  - Without a root, or with a root other than the recorded one, a
    linked record answers `unverified`; the unlinked records keep
    `unlinked`.
  - The CLI answers `audit` with the exit codes 0 (nothing to notice)
    and 1 (a `modified`, `missing` or `unverified` record exists).

Conventions:
    - One database and one vault root per test, under a temporary
      directory.
    - `now` is fixed; no test reads the clock.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    DRIFT_STATES,
    audit_drift,
    remember_decision,
    save_checkpoint,
)

_SCRIPT = REPO / "sieve_recall.py"
# the repo's own file rides when the tests run inside the checkout,
# the installed wheel rides when the file was copied out for a
# wheel check and the checkout is not there
CLI = ([sys.executable, str(_SCRIPT)] if _SCRIPT.exists()
       else [sys.executable, "-m", "sieve_recall"])

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731

EMPTY_COUNTS = {"fresh": 0, "modified": 0, "missing": 0,
                "unlinked": 0, "unverified": 0}


def run(args, cwd):
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(CLI + [str(a) for a in args], capture_output=True,
                          encoding="utf-8", cwd=cwd, env=env)


class AuditCase(unittest.TestCase):
    """Shared database and vault root."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)
        self.db = str(self.base / "memory.db")
        self.root = self.base / "vault"
        (self.root / "notes").mkdir(parents=True)

    def remember(self, entity="app", category="goal", summary="s",
                 reason="r", **kwargs):
        kwargs.setdefault("actor", "human")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, category, summary, reason,
                                 **kwargs)

    def checkpoint(self, entity="app", label="m1", **kwargs):
        kwargs.setdefault("actor", "human")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return save_checkpoint(self.db, entity, label, "state", "action",
                               **kwargs)

    def link_note(self, rel="notes/plan.md", body=b"plan body\n"):
        path = self.root.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return rel


class T01_Counts(AuditCase):
    """The counts carry all five states and the record number."""

    def test_an_empty_database_answers_all_zeroes(self):
        result = audit_drift(self.db)
        self.assertEqual(result["counts"], EMPTY_COUNTS)
        self.assertEqual(result["records"], 0)
        self.assertEqual(result["items"], [])

    def test_the_counts_carry_every_state_key(self):
        self.remember()
        result = audit_drift(self.db)
        self.assertEqual(list(result["counts"].keys()), list(DRIFT_STATES))
        self.assertEqual(result["records"], 1)

    def test_unlinked_records_stay_unlinked(self):
        self.remember()
        self.checkpoint()
        result = audit_drift(self.db, root=self.root)
        self.assertEqual(result["counts"],
                         {"fresh": 0, "modified": 0, "missing": 0,
                          "unlinked": 2, "unverified": 0})
        self.assertEqual(result["records"], 2)
        self.assertEqual(result["items"], [])

    def test_a_fresh_note_answers_fresh(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        result = audit_drift(self.db, root=self.root)
        self.assertEqual(result["counts"],
                         {"fresh": 1, "modified": 0, "missing": 0,
                          "unlinked": 0, "unverified": 0})
        self.assertEqual(
            result["items"],
            [{"kind": "decision", "id": 1, "entity": "app",
              "drift_status": "fresh"}],
        )

    def test_a_changed_note_answers_modified(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(b"changed\n")
        result = audit_drift(self.db, root=self.root)
        self.assertEqual(result["counts"],
                         {"fresh": 0, "modified": 1, "missing": 0,
                          "unlinked": 0, "unverified": 0})

    def test_a_gone_note_answers_missing(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        path = self.root.joinpath(*rel.split("/"))
        path.unlink()
        result = audit_drift(self.db, root=self.root)
        self.assertEqual(result["counts"],
                         {"fresh": 0, "modified": 0, "missing": 1,
                          "unlinked": 0, "unverified": 0})

    def test_a_restored_note_answers_fresh_again(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(b"changed\n")
        self.assertEqual(
            audit_drift(self.db, root=self.root)["counts"]["modified"], 1)
        path.write_bytes(b"plan body\n")
        result = audit_drift(self.db, root=self.root)
        self.assertEqual(result["counts"],
                         {"fresh": 1, "modified": 0, "missing": 0,
                          "unlinked": 0, "unverified": 0})


class T02_Items(AuditCase):
    """The items list the linked records, ascending by id."""

    def test_both_kinds_ride_the_items(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        self.remember()
        self.checkpoint(label="m1",
                        root=self.root, prompt_note_path=rel)
        self.checkpoint(label="m2")
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(b"changed\n")
        result = audit_drift(self.db, root=self.root)
        self.assertEqual(result["records"], 4)
        self.assertEqual(
            result["items"],
            [
                {"kind": "decision", "id": 1, "entity": "app",
                 "drift_status": "modified"},
                {"kind": "checkpoint", "id": 1, "entity": "app",
                 "drift_status": "modified"},
            ],
        )

    def test_the_ids_ride_ascending(self):
        first = self.link_note("notes/one.md", b"one\n")
        second = self.link_note("notes/two.md", b"two\n")
        self.remember(root=self.root, note_rel_path=second)
        self.remember(root=self.root, note_rel_path=first)
        for rel in (first, second):
            self.root.joinpath(*rel.split("/")).write_bytes(b"changed\n")
        result = audit_drift(self.db, root=self.root)
        self.assertEqual([item["id"] for item in result["items"]], [1, 2])

    def test_the_checkpoint_prompt_ride_the_items(self):
        rel = self.link_note()
        self.checkpoint(root=self.root, prompt_note_path=rel)
        self.link_note(body=b"changed\n")
        result = audit_drift(self.db, root=self.root)
        self.assertEqual(
            result["items"],
            [{"kind": "checkpoint", "id": 1, "entity": "app",
              "drift_status": "modified"}],
        )


class T03_Unverified(AuditCase):
    """A link without a comparable root answers unverified."""

    def test_without_a_root(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        self.checkpoint(root=self.root, prompt_note_path=rel)
        result = audit_drift(self.db)
        self.assertEqual(result["counts"],
                         {"fresh": 0, "modified": 0, "missing": 0,
                          "unlinked": 0, "unverified": 2})
        self.assertEqual(
            result["items"],
            [
                {"kind": "decision", "id": 1, "entity": "app",
                 "drift_status": "unverified"},
                {"kind": "checkpoint", "id": 1, "entity": "app",
                 "drift_status": "unverified"},
            ],
        )

    def test_with_another_root(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        other = self.base / "other"
        (other / "notes").mkdir(parents=True)
        (other / "notes" / "plan.md").write_bytes(b"plan body\n")
        result = audit_drift(self.db, root=other)
        self.assertEqual(result["counts"]["unverified"], 1)
        self.assertEqual(result["counts"]["unlinked"], 0)


class T04_CliAudit(AuditCase):
    """`sieve-recall audit` answers the same words and exit codes."""

    def test_the_json_answer(self):
        import json

        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        self.remember()
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(b"changed\n")
        proc = run(["audit", "--db", self.db, "--root", self.root,
                    "--json"], self.base)
        self.assertEqual(proc.returncode, 1, proc.stdout)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["records"], 2)
        self.assertEqual(answer["counts"]["modified"], 1)
        self.assertEqual(answer["counts"]["unlinked"], 1)
        self.assertEqual(answer["items"],
                         [{"kind": "decision", "id": 1, "entity": "app",
                           "drift_status": "modified"}])

    def test_the_human_answer(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(b"changed\n")
        proc = run(["audit", "--db", self.db, "--root", self.root,
                    "--lang", "ja"], self.base)
        self.assertEqual(
            proc.stdout,
            "記録 1 件\n"
            "fresh 0、modified 1、missing 0、unlinked 0、unverified 0\n"
            "#1 decision app modified\n",
        )

    def test_the_exit_codes(self):
        self.remember()
        proc = run(["audit", "--db", self.db, "--root", self.root],
                   self.base)
        self.assertEqual(proc.returncode, 0)
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        path = self.root.joinpath(*rel.split("/"))
        path.unlink()
        proc = run(["audit", "--db", self.db, "--root", self.root],
                   self.base)
        self.assertEqual(proc.returncode, 1)
        proc = run(["audit", "--db", self.db], self.base)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("unverified", proc.stdout)


if __name__ == "__main__":
    unittest.main()
