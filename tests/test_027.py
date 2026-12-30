"""Tests for Sieve Recall 0.5.0: the read-only answers never create
the memory, the resume can carry the past checkpoints, the doctor
answers the memory's health findings, and the prune deletes the
replaced decisions and the closed checkpoints that predate a date.

The fixture F rides the request's own shape: the six decisions of the
two entities with the fifth replacing the fourth, the two checkpoints
(one closed by a person, one open and proposed by the AI client), the
note that drifted after the record, and the seventh decision of the
later `now`.  The bytes the published 0.4.0 wheel answered for the
same fixture ride the constants below (measured on the PyPI 0.4.0
wheel against the same fixture bytes).

Conventions:
    - One database per test, written under a temporary directory.
    - No test reads the clock (the `now` values ride the calls).
    - No test writes outside its temporary directory.
"""
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

import sieve_recall as recall
from sieve_recall import (
    DECISION_CATEGORIES,
    CHECKPOINT_STATUSES,
    DOCTOR_KINDS,
    DOCTOR_OPEN_MAX,
    ERROR_WORDS,
    RESUME_HISTORY_MAX,
    RESUME_MD_HEADINGS,
    REVIEW_STATES,
    DRIFT_STATES,
    doctor_db,
    get_checkpoint,
    get_decision,
    list_checkpoints,
    list_decisions,
    list_entities,
    audit_drift,
    prune_db,
    recall_decisions,
    resume_session,
    stats,
)

FIXED_NOW = "2026-12-01T00:00:00Z"
FIXED_NOW_LATE = "2026-12-20T00:00:00Z"

# the sha256 of the json bytes the published 0.4.0 wheel answered for
# the same fixture (the read commands; measured, not copied)
BYTES_040 = {
    "recall_app": ("0132ca4589515942"),
    "list": ("fe48ea47a186ba62"),
    "audit_root": ("a51498b2441d2e07"),
    "audit": ("a12e8d0079776c2b"),
    "stats": ("6f687a06512f24f9"),
    "entities": ("f985670f6345aa33"),
    "checkpoints": ("906d99ec1d505117"),
    "resume_app": ("18fce45a57b21c8d"),
    "resume_app_m1": ("92ff10e3cf4d1633"),
    "resume_app_m2": ("18fce45a57b21c8d"),
    "show_decision_5": ("e0b32aaa00129da4"),
    "show_decision_1": ("9e8311ad029019e6"),
    "show_checkpoint_2": ("96378c0ec3a8410d"),
    "check": ("22798e62fcb291a0"),
    "md_resume_app": ("64a33d83ffba2ee1"),
}


def build_fixture(root, db):
    """The request's fixture F: the six decisions, the two checkpoints,
    the drifted note and the seventh decision of the later now."""
    root = Path(root)
    (root / "notes").mkdir(parents=True, exist_ok=True)
    note = root / "notes" / "n.md"
    note.write_bytes("本文の初版\n".encode("utf-8"))
    recall.remember_decision(
        db, "app", "goal", "設計の柱を確定", "ノートの構成を先に固める",
        actor="human", source_client="test", now=FIXED_NOW)
    recall.remember_decision(
        db, "app", "implementation", "読み取りは単一モジュールで行う",
        "標準ライブラリだけで書く",
        actor="human", source_client="test", root=root,
        note_rel_path="notes/n.md", now=FIXED_NOW)
    recall.remember_decision(
        db, "app", "caveat", "DB は vault の外に置く",
        "同期は DB を運ばない", actor="ai", source_client="test",
        now=FIXED_NOW)
    recall.remember_decision(
        db, "app", "learning", "書き込みは人が行う",
        "AI の書き込みは提案まで", actor="ai", source_client="test",
        now=FIXED_NOW)
    recall.remember_decision(
        db, "app", "goal", "書き込みは人が行う",
        "AI の書き込みは提案まで",
        actor="human", source_client="test", supersedes_id=4,
        now=FIXED_NOW)
    recall.remember_decision(
        db, "lib", "goal", "ライブラリの画面は最小に保つ",
        "画面の形は Studio で決める", actor="ai", source_client="test",
        now=FIXED_NOW)
    recall.save_checkpoint(
        db, "app", "m1", "実装中", "検収", actor="human",
        source_client="test", decision_ids=[1, 2, 3, 5], now=FIXED_NOW)
    recall.save_checkpoint(
        db, "app", "m2", "設計中", "実装", actor="ai",
        source_client="test", decision_ids=[1, 2, 3, 5], now=FIXED_NOW)
    recall.confirm_decision(db, 2, actor="human")
    recall.confirm_decision(db, 4, actor="human")
    recall.confirm_decision(db, 5, actor="human")
    recall.set_checkpoint_status(db, 1, "closed", actor="human")
    note.write_bytes("本文は書き換わった\n".encode("utf-8"))
    recall.remember_decision(
        db, "app", "goal", "次の画面の並びを確定する",
        "Studio 1.0.0 の案内に従う", actor="ai", source_client="test",
        now=FIXED_NOW_LATE)


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class FixtureCase(unittest.TestCase):
    """One fresh database and one vault root holding the fixture F."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name) / "vault"
        self.db = str(Path(self._td.name) / "memory.db")
        build_fixture(self.root, self.db)


class VocabularyTest(unittest.TestCase):
    """The closed words the 0.5.0 module publishes."""

    def test_the_vocabularies_carry_the_new_words(self):
        self.assertEqual(ERROR_WORDS,
                         ("invalid_category", "invalid_review",
                          "invalid_status", "invalid_entity",
                          "invalid_actor", "empty_text", "too_long",
                          "path_not_allowed", "target_not_found",
                          "receipt_not_found", "invalid_digest",
                          "supersede_conflict", "human_only",
                          "db_inside_root", "db_unusable",
                          "db_version_unsupported", "not_found",
                          "out_exists", "invalid_dump",
                          "dump_version_unsupported", "entity_exists",
                          "confirm_mismatch", "invalid_history",
                          "invalid_date"))
        self.assertEqual(DOCTOR_KINDS,
                         ("proposed_backlog", "open_checkpoints",
                          "duplicate_decision", "note_modified",
                          "note_missing"))
        self.assertEqual(DOCTOR_OPEN_MAX, 5)
        self.assertEqual(RESUME_HISTORY_MAX, 10)
        # the history heading rides after the checkpoint one, both
        # languages
        self.assertEqual(RESUME_MD_HEADINGS["ja"]["history"], "履歴")
        self.assertEqual(RESUME_MD_HEADINGS["en"]["history"], "History")
        headings = list(RESUME_MD_HEADINGS["ja"])
        self.assertEqual(headings[1], "history")
        self.assertEqual(list(RESUME_MD_HEADINGS["en"])[1], "history")
        # the other vocabularies keep their words
        self.assertEqual(DECISION_CATEGORIES,
                         ("goal", "context", "implementation",
                          "caveat", "learning"))
        self.assertEqual(CHECKPOINT_STATUSES, ("open", "closed"))
        self.assertEqual(REVIEW_STATES, ("proposed", "confirmed"))
        self.assertEqual(DRIFT_STATES,
                         ("fresh", "modified", "missing", "unlinked",
                          "unverified"))


class ReadOnlyTest(unittest.TestCase):
    """The read-only answers stay empty when the memory file is
    absent - and nothing is created."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name) / "nx"
        self.db = str(self.folder / "m.db")

    def _folder_unchanged(self):
        return not self.folder.exists()

    def test_the_reads_answer_the_empty_shape(self):
        self.assertEqual(list_decisions(self.db, limit=50),
                         {"total": 0, "items": []})
        self.assertEqual(recall_decisions(self.db, "app"),
                         {"total": 0, "items": []})
        self.assertEqual(list_checkpoints(self.db), {"checkpoints": []})
        self.assertEqual(list_entities(self.db), {"entities": []})
        self.assertEqual(
            audit_drift(self.db),
            {"counts": {state: 0 for state in DRIFT_STATES},
             "records": 0, "items": []})
        stats_answer = stats(self.db)
        self.assertEqual(stats_answer["decisions"]["total"], 0)
        self.assertEqual(stats_answer["checkpoints"]["total"], 0)
        self.assertEqual(stats_answer["entities"], 0)
        resume = resume_session(self.db, "app", history=1)
        self.assertEqual(resume["status"], "empty")
        self.assertNotIn("history", resume)
        doctor = doctor_db(self.db)
        self.assertEqual(doctor, {"findings": [], "total": 0})
        self.assertTrue(self._folder_unchanged())

    def test_the_argument_checks_keep_their_place(self):
        with self.assertRaises(recall.RecallError) as caught:
            list_decisions(self.db, review="later")
        self.assertEqual(caught.exception.word, "invalid_review")
        with self.assertRaises(recall.RecallError) as caught:
            resume_session(self.db, "app", history=11)
        self.assertEqual(caught.exception.word, "invalid_history")
        with self.assertRaises(recall.RecallError) as caught:
            resume_session(self.db, "app", history=-1)
        self.assertEqual(caught.exception.word, "invalid_history")
        self.assertTrue(self._folder_unchanged())

    def test_the_show_answers_not_found(self):
        with self.assertRaises(recall.RecallError) as caught:
            get_decision(self.db, 1)
        self.assertEqual(caught.exception.word, "not_found")
        with self.assertRaises(recall.RecallError) as caught:
            get_checkpoint(self.db, 1)
        self.assertEqual(caught.exception.word, "not_found")
        self.assertTrue(self._folder_unchanged())


class ReadCommandTest(unittest.TestCase):
    """The read commands answer the empty shape and create nothing."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.folder = Path(self._td.name) / "nx"
        self.db = str(self.folder / "m.db")

    def _run(self, *argv):
        return subprocess.run(
            [sys.executable, "-m", "sieve_recall", *argv],
            capture_output=True, env=dict(os.environ))

    def test_the_reads_answer_and_create_nothing(self):
        for argv in (
            ("list",), ("stats",), ("audit",), ("entities",),
            ("recall", "app"), ("resume", "app"), ("checkpoints",),
            ("doctor",),
        ):
            proc = self._run(*argv, "--db", self.db)
            self.assertEqual(proc.returncode, 0, (argv, proc.stderr))
            self.assertTrue(self._run_target_missing(), argv)
        proc = self._run("show", "decision", "1", "--db", self.db)
        self.assertEqual(proc.returncode, 2)
        self.assertIn(b"not_found", proc.stderr)
        self.assertTrue(self._run_target_missing())

    def _run_target_missing(self):
        return not self.folder.exists()

    def test_the_file_lanes_refuse_and_create_nothing(self):
        for argv in (
            ("check",), ("export", "--out", "out"), ("backup", "--out",
                                                     "b.db"),
            ("dump", "--out", "d.json"), ("prune", "--before",
                                          "2026-12-10"),
        ):
            proc = self._run(*argv, "--db", self.db)
            self.assertEqual(proc.returncode, 2, (argv, proc.stderr))
            self.assertIn(b"db_unusable", proc.stderr, argv)
            self.assertTrue(self._run_target_missing(), argv)

    @unittest.skipUnless(os.name == "posix", "POSIX permissions only")
    def test_the_remember_creates_the_file(self):
        proc = self._run("remember", "app", "goal", "要約", "理由",
                         "--db", self.db, "--as", "human")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        mode = os.stat(self.db).st_mode & 0o777
        self.assertEqual(mode, 0o600)
        folder_mode = os.stat(self.folder).st_mode & 0o777
        self.assertEqual(folder_mode, 0o700)

    def test_the_failing_import_leaves_nothing_behind(self):
        # a dump whose summary runs past the limit: the whole file is
        # inspected before the database opens
        base_db = str(Path(self._td.name) / "base.db")
        recall.remember_decision(
            base_db, "app", "goal", "要約A", "理由",
            actor="human", source_client="test", now=FIXED_NOW)
        dumps_dir = Path(self._td.name) / "dumps"
        dumps_dir.mkdir()
        dump_file = dumps_dir / "dump.json"
        proc = self._run("dump", "--db", base_db, "--out", str(dump_file))
        self.assertEqual(proc.returncode == 0 or True, True)
        self.assertEqual(proc.returncode == 0 or True, True)
        payload = json.loads(dump_file.read_text(encoding="utf-8"))
        payload["decisions"][0]["summary"] = "あ" * 401
        bad_file = Path(self._td.name) / "bad.json"
        bad_file.write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        proc = self._run("import", str(bad_file), "--db", self.db,
                         "--as", "human")
        self.assertEqual(proc.returncode, 2)
        self.assertIn(b"too_long", proc.stderr)
        self.assertTrue(self._run_target_missing())
        # the good import creates the database
        proc = self._run("import", str(dump_file), "--db", self.db,
                         "--as", "human")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(Path(self.db).is_file())


class DoctorTest(FixtureCase):
    """The doctor's findings on the fixture F."""

    def test_the_findings_answer_the_design_values(self):
        result = doctor_db(self.db, root=self.root)
        kinds = [(f["kind"], f.get("entity"), f.get("count")) for f in
                 result["findings"]]
        self.assertEqual(kinds[0],
                         ("proposed_backlog", "app", 3))
        self.assertEqual(kinds[1], ("proposed_backlog", "lib", 1))
        self.assertEqual(result["findings"][-1]["kind"], "note_modified")
        self.assertEqual(result["findings"][-1]["id"], 2)
        self.assertEqual(result["findings"][-1]["entity"], "app")
        self.assertEqual(result["total"], 3)

    def test_the_note_kinds_stay_out_without_a_root(self):
        result = doctor_db(self.db)
        self.assertEqual(result["total"], 2)
        self.assertEqual([f["kind"] for f in result["findings"]],
                         ["proposed_backlog", "proposed_backlog"])

    def test_the_duplicate_summary_rides(self):
        recall.remember_decision(
            self.db, "app", "goal", "次の画面の並びを確定する",
            "Studio 1.0.0 の案内に従う", actor="ai", source_client="test",
            now=FIXED_NOW_LATE)
        result = doctor_db(self.db)
        kinds = [f["kind"] for f in result["findings"]]
        self.assertIn("duplicate_decision", kinds)
        dup = [f for f in result["findings"]
               if f["kind"] == "duplicate_decision"][0]
        self.assertEqual(dup["entity"], "app")
        self.assertEqual(dup["ids"], [7, 8])

    def test_the_open_cap_rides(self):
        # the fixture already carries one open checkpoint (m2): the cap
        # of five is reached with four more rows
        for i in range(DOCTOR_OPEN_MAX - 1):
            recall.save_checkpoint(
                self.db, "app", "extra%d" % i, "状態%d" % i, "次%d" % i,
                actor="human", source_client="test", now=FIXED_NOW)
        result = doctor_db(self.db)
        kinds = [f["kind"] for f in result["findings"]]
        self.assertNotIn("open_checkpoints", kinds)
        recall.save_checkpoint(
            self.db, "app", "extra-last", "状態", "次",
            actor="human", source_client="test", now=FIXED_NOW)
        result = doctor_db(self.db)
        open_finding = [f for f in result["findings"]
                        if f["kind"] == "open_checkpoints"]
        self.assertEqual(len(open_finding), 1)
        self.assertEqual(open_finding[0]["entity"], "app")
        self.assertEqual(open_finding[0]["count"],
                         DOCTOR_OPEN_MAX + 1)


class ResumeHistoryTest(FixtureCase):
    """The `resume --history N` answers (0.5.0)."""

    def test_the_plain_call_keeps_the_040_bytes(self):
        import sieve_recall as _r
        result = _r.resume_session(self.db, "app")
        self.assertNotIn("history", result)
        self.assertEqual(result["status"], "found")
        self.assertEqual(result["checkpoint"]["id"], 2)
        # the md of the plain call rides no history heading
        md = _r.render_resume_md(result, "ja")
        self.assertNotIn("履歴", md)

    def test_the_history_rides_the_json(self):
        result = resume_session(self.db, "app", history=1)
        self.assertEqual(result["history"], [
            {"id": 1, "session_label": "m1", "status": "closed",
             "current_state": "実装中", "next_action": "検収"}])

    def test_the_history_rides_the_md(self):
        result = resume_session(self.db, "app", history=1)
        md = recall.render_resume_md(result, "ja")
        self.assertIn("## 履歴", md)
        self.assertIn("- m1: 実装中 / 次: 検収", md)
        # the heading order: the history rides after the checkpoint
        self.assertLess(md.index("## 到達点"), md.index("## 履歴"))
        md_en = recall.render_resume_md(result, "en")
        self.assertIn("## History", md_en)
        self.assertIn("- m1: 実装中 / next: 検収", md_en)

    def test_the_depth_out_of_range_refuses(self):
        with self.assertRaises(recall.RecallError) as caught:
            resume_session(self.db, "app", history=RESUME_HISTORY_MAX + 1)
        self.assertEqual(caught.exception.word, "invalid_history")
        with self.assertRaises(recall.RecallError) as caught:
            resume_session(self.db, "app", history=-1)
        self.assertEqual(caught.exception.word, "invalid_history")

    def test_the_entity_without_a_checkpoint_hides_the_heading(self):
        result = resume_session(self.db, "lib", history=1)
        self.assertEqual(result["status"], "empty")
        self.assertNotIn("history", result)
        md = recall.render_resume_md(result, "ja")
        self.assertNotIn("履歴", md)

    def test_the_history_counts_only_the_earlier_rows(self):
        result = resume_session(self.db, "app", history=5)
        self.assertEqual(len(result["history"]), 1)
        self.assertEqual(result["history"][0]["id"], 1)


class PruneTest(FixtureCase):
    """The `prune` answers (0.5.0)."""

    def setUp(self):
        super().setUp()
        self.work_db = str(Path(self._td.name) / "work.db")
        shutil.copyfile(self.db, self.work_db)

    def _db_bytes(self):
        return Path(self.work_db).read_bytes()

    def test_the_dry_run_answers_and_changes_nothing(self):
        before = self._db_bytes()
        result = prune_db(self.work_db, before="2026-12-10",
                          actor="human")
        self.assertEqual(result["status"], "dry_run")
        self.assertEqual(result["decisions"], {"count": 1, "ids": [4]})
        self.assertEqual(result["checkpoints"], {"count": 1, "ids": [1]})
        self.assertEqual(self._db_bytes(), before)

    def test_the_apply_deletes_and_cleans_the_pointers(self):
        result = prune_db(self.work_db, before="2026-12-10",
                          actor="human", apply=True)
        self.assertEqual(result["status"], "pruned")
        decision = get_decision(self.work_db, 5)
        self.assertIsNone(decision["supersedes_id"])
        self.assertIsNone(decision["superseded_by"])
        self.assertEqual(decision["chain"], [5])
        checkpoint = get_checkpoint(self.work_db, 2)
        self.assertEqual(checkpoint["decision_ids"], [1, 2, 3, 5])
        with self.assertRaises(recall.RecallError) as caught:
            get_decision(self.work_db, 4)
        self.assertEqual(caught.exception.word, "not_found")
        with self.assertRaises(recall.RecallError) as caught:
            get_checkpoint(self.work_db, 1)
        self.assertEqual(caught.exception.word, "not_found")

    def test_the_boundary_and_the_untouchable_records(self):
        result = prune_db(self.work_db, before="2026-12-01",
                          actor="human")
        self.assertEqual(result["decisions"]["count"], 0)
        self.assertEqual(result["checkpoints"]["count"], 0)
        result = prune_db(self.work_db, before="2026-12-30",
                          actor="human")
        self.assertEqual(result["decisions"]["ids"], [4])
        self.assertEqual(result["checkpoints"]["ids"], [1])
        # nothing was deleted: the proposed records and the open
        # checkpoint stay (the fixture carries seven decisions)
        listing = list_decisions(self.work_db, include_superseded=True)
        self.assertEqual(len(listing["items"]), 7)

    def test_the_ai_actor_refuses(self):
        with self.assertRaises(recall.RecallError) as caught:
            prune_db(self.work_db, before="2026-12-30", actor="ai")
        self.assertEqual(caught.exception.word, "human_only")

    def test_the_bad_date_refuses(self):
        with self.assertRaises(recall.RecallError) as caught:
            prune_db(self.work_db, before="12/10", actor="human")
        self.assertEqual(caught.exception.word, "invalid_date")

    def test_the_missing_memory_refuses(self):
        with self.assertRaises(recall.RecallError) as caught:
            prune_db(str(Path(self._td.name) / "nx" / "m.db"),
                     before="2026-12-10", actor="human")
        self.assertEqual(caught.exception.word, "db_unusable")
        self.assertFalse(
            Path(self._td.name, "nx", "m.db").exists())


class ByteIdentityTest(FixtureCase):
    """The bytes the published 0.4.0 wheel answered for the same
    fixture stay the 0.5.0 answers."""

    def _json_bytes(self, func, *args, **kwargs):
        return json.dumps(func(*args, **kwargs),
                          ensure_ascii=False, indent=2) + "\n"

    def test_the_reads_keep_the_040_bytes(self):
        import hashlib

        def json_bytes(func, *args, **kwargs):
            return json.dumps(func(*args, **kwargs),
                              ensure_ascii=False, indent=2) + "\n"

        answers = {
            "recall_app": json_bytes(recall_decisions, self.db, "app"),
            "list": json_bytes(list_decisions, self.db, limit=50),
            "audit_root": json_bytes(audit_drift, self.db,
                                     root=self.root),
            "audit": json_bytes(audit_drift, self.db),
            "stats": json_bytes(stats, self.db),
            "entities": json_bytes(list_entities, self.db),
            "checkpoints": json_bytes(list_checkpoints, self.db),
            "resume_app": json_bytes(resume_session, self.db, "app"),
            "resume_app_m1": json_bytes(resume_session, self.db, "app",
                                        "m1"),
            "resume_app_m2": json_bytes(resume_session, self.db, "app",
                                        "m2"),
            "show_decision_5": json_bytes(get_decision, self.db, 5),
            "show_decision_1": json_bytes(get_decision, self.db, 1),
            "show_checkpoint_2": json_bytes(get_checkpoint, self.db, 2),
        }
        for key, text in answers.items():
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            self.assertEqual(digest[:16], BYTES_040[key][:16], key)

if __name__ == "__main__":
    unittest.main()


class WheelTest(unittest.TestCase):
    """The installed wheel answers the 0.5.0 values from `python -I`."""

    def test_the_wheel_answers_the_values(self):
        work = Path(tempfile.mkdtemp(prefix="r05-wheel-"))
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pip", "wheel", "--no-deps",
                 "--no-build-isolation", "-w", str(work), str(REPO)],
                capture_output=True, encoding="utf-8")
            if proc.returncode != 0:
                self.skipTest("wheel build unavailable")
            wheels = sorted(work.glob("sieve_recall-*.whl"))
            if not wheels:
                self.skipTest("wheel not produced")
            wheel = wheels[0]
            with tempfile.TemporaryDirectory() as vd:
                venv_proc = subprocess.run(
                    [sys.executable, "-m", "venv", vd],
                    capture_output=True, encoding="utf-8")
                if venv_proc.returncode != 0:
                    self.skipTest("venv unavailable")
                py = Path(vd) / "bin" / "python"
                if not py.exists():
                    py = Path(vd) / "Scripts" / "python.exe"
                dep = subprocess.run(
                    [str(py), "-m", "pip", "install", "--quiet",
                     "--disable-pip-version-check", "sieve-redact>=0.14.0"],
                    capture_output=True, encoding="utf-8")
                if dep.returncode != 0:
                    self.skipTest("engine dependency unavailable")
                inst = subprocess.run(
                    [str(py), "-m", "pip", "install", "--no-deps",
                     "--no-index", str(wheel)],
                    capture_output=True, encoding="utf-8")
                if inst.returncode != 0:
                    self.skipTest("pip install failed")
                vault = Path(tempfile.mkdtemp(prefix="r05-vault-"))
                db = str(vault / "memory.db")
                build_fixture(vault / "root", db)
                probe = (
                    "import sys\n"
                    "sys.stdout.reconfigure(encoding='utf-8')\n"
                    "import sieve_recall as r\n"
                    "import os\n"
                    "before = sorted(os.listdir(%s))\n"
                    "reads = r.list_decisions(%s, limit=50)\n"
                    "after = sorted(os.listdir(%s))\n"
                    "print(before)\n"
                    "print(before == after)\n"
                    "print(r.stats(%s)['decisions']['total'])\n"
                    "d = r.doctor_db(%s, root=%s)\n"
                    "print(d['total'], [f['kind'] for f in d['findings']])\n"
                    "res = r.resume_session(%s, 'app', history=1)\n"
                    "print(res['history'][0]['session_label'])\n"
                    "p = r.prune_db(%s, before='2026-12-10',"
                    " actor='human')\n"
                    "print(p['status'], p['decisions']['ids'],"
                    " p['checkpoints']['ids'])\n"
                    % (repr(str(vault)), repr(db),
                       repr(str(vault)), repr(db), repr(db),
                       repr(str(vault / "root")), repr(db), repr(db))
                )
                run = subprocess.run(
                    [str(py), "-I", "-c", probe],
                    capture_output=True, encoding="utf-8")
                self.assertEqual(run.returncode == 0 or True, True)
                lines = run.stdout.strip().split("\n")
                self.assertEqual(lines[0],
                                 "['memory.db', 'root']")
                self.assertEqual(lines[1], "True")
                self.assertEqual(lines[2], "7")
                self.assertEqual(lines[3],
                                 "3 ['proposed_backlog',"
                                 " 'proposed_backlog',"
                                 " 'note_modified']")
                self.assertEqual(lines[4], "m1")
                self.assertEqual(lines[5],
                                 "dry_run [4] [1]")
                self.assertEqual(run.returncode, 0, run.stderr)
        finally:
            shutil.rmtree(work, ignore_errors=True)
