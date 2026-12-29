"""Sieve Recall 0.3.0 — the export counts answer the written lines.

What is fixed here:
  - The `index.md` count of an entity and the `--json` `decisions` of
    the export answer the records the export actually lists: the
    confirmed decisions and the replaced ones, with
    `--include-proposed` adding the proposed ones. The checkpoint
    counts stay the record counts.
  - An entity whose decisions all stay `proposed` by default keeps its
    empty per-entity file and its index line, now with the count of
    the listed records (zero).
  - The human answer of the export carries the same counts.

Conventions:
    - One database and one vault root per test, under a temporary
      directory.
    - `now` is fixed; no test reads the clock.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    export_markdown,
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


def run(args, cwd):
    import os

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(CLI + [str(a) for a in args], capture_output=True,
                          encoding="utf-8", cwd=cwd, env=env)


class ExportCase(unittest.TestCase):
    """One fresh database and vault root per test."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.base = Path(self._td.name)
        self.db = str(self.base / "memory.db")
        self.root = self.base / "vault"
        self.root.mkdir()

    def remember(self, entity="app", category="goal", summary="s",
                 reason="r", **kwargs):
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, category, summary, reason,
                                 **kwargs)

    def index_lines(self, out):
        text = (out / "index.md").read_text(encoding="utf-8")
        return {line.split(" 判断")[0].lstrip("- "): line
                for line in text.splitlines()}


class T01_IndexCounts(ExportCase):
    """The index counts the listed records of each entity."""

    def build_fixture(self):
        self.remember(summary="one", actor="human")            # 1 confirmed
        self.remember(summary="two", actor="human",
                      supersedes_id=1)                          # 2 confirmed
        self.remember(summary="three", category="caveat")       # 3 proposed
        self.remember(summary="old", category="learning",
                      actor="human")                            # 4 superseded
        self.remember(summary="new", category="learning",
                      actor="human", supersedes_id=4)           # 5 confirmed
        self.remember(entity="lib", summary="lib one")          # 6 proposed
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)

    def test_the_default_counts_the_listed_lines(self):
        self.build_fixture()
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja")
        self.assertEqual(
            result,
            {"status": "exported",
             "files": ["index.md", "decisions/app.md", "decisions/lib.md",
                       "checkpoints.md"],
             "decisions": 4, "checkpoints": 1},
        )
        lines = self.index_lines(out)
        self.assertIn("判断 4 件", lines["[app](decisions/app.md)"])
        self.assertIn("判断 0 件", lines["[lib](decisions/lib.md)"])
        app_lines = [line for line
                     in (out / "decisions" / "app.md").read_text(
                         encoding="utf-8").splitlines()
                     if line.startswith("- ")]
        self.assertEqual(len(app_lines), 4)

    def test_include_proposed_adds_the_proposed_lines(self):
        self.build_fixture()
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja",
                                 include_proposed=True)
        self.assertEqual(result["decisions"], 6)
        lines = self.index_lines(out)
        self.assertIn("判断 5 件", lines["[app](decisions/app.md)"])
        self.assertIn("判断 1 件", lines["[lib](decisions/lib.md)"])
        app_lines = [line for line
                     in (out / "decisions" / "app.md").read_text(
                         encoding="utf-8").splitlines()
                     if line.startswith("- ")]
        self.assertEqual(len(app_lines), 5)

    def test_the_json_answer_counts_the_listed_lines(self):
        self.build_fixture()
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja")
        self.assertEqual(result["decisions"], 4)
        out = self.base / "out2"
        result = export_markdown(self.db, out, lang="ja",
                                 include_proposed=True)
        self.assertEqual(result["decisions"], 6)
        self.assertEqual(result["checkpoints"], 1)

    def test_the_checkpoint_counts_stay_the_record_counts(self):
        self.build_fixture()
        save_checkpoint(self.db, "app", "m2", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja")
        self.assertEqual(result["checkpoints"], 2)
        lines = self.index_lines(out)
        self.assertIn("チェックポイント 2 件", lines["[app](decisions/app.md)"])


class T02_EmptyEntities(ExportCase):
    """An entity without listed decisions keeps its file and its line."""

    def test_a_proposed_only_entity_stays_empty_by_default(self):
        self.remember(summary="waiting")
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja")
        self.assertEqual(result["decisions"], 0)
        self.assertEqual((out / "decisions" / "app.md").read_bytes(), b"")
        self.assertIn("[app]", (out / "index.md").read_text(encoding="utf-8"))
        lines = self.index_lines(out)
        self.assertIn("判断 0 件", lines["[app](decisions/app.md)"])

    def test_a_proposed_only_entity_lists_with_include_proposed(self):
        self.remember(summary="waiting")
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja",
                                 include_proposed=True)
        self.assertEqual(result["decisions"], 1)
        lines = self.index_lines(out)
        self.assertIn("判断 1 件", lines["[app](decisions/app.md)"])

    def test_a_superseded_only_entity_lists_its_old_records(self):
        first = self.remember(summary="old", actor="human")
        self.remember(summary="new", actor="human",
                      supersedes_id=first["decision_id"])
        from sieve_recall import forget_decision

        forget_decision(self.db, first["decision_id"], actor="human")
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja")
        self.assertEqual(result["decisions"], 1)

    def test_a_checkpoint_only_entity_has_no_decision_file(self):
        save_checkpoint(self.db, "web", "w1", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)
        out = self.base / "out"
        result = export_markdown(self.db, out, lang="ja")
        self.assertEqual(result["files"],
                         ["index.md", "checkpoints.md"])
        self.assertIn("web 判断 0 件、チェックポイント 1 件",
                      (out / "index.md").read_text(encoding="utf-8"))


class T03_CliExportCounts(ExportCase):
    """`sieve-recall export` answers the listed counts on every surface."""

    def test_the_human_answer(self):
        self.remember(summary="one", actor="human")
        self.remember(summary="two")            # proposed
        proc = run(["export", "--db", self.db, "--out",
                    str(self.base / "out"), "--lang", "ja"], self.base)
        self.assertEqual(
            proc.stdout,
            "判断 1 件、チェックポイント 0 件を 3 ファイルに書き出し\n"
            "index.md\n"
            "decisions/app.md\n"
            "checkpoints.md\n",
        )

    def test_the_json_answer(self):
        self.remember(summary="one", actor="human")
        self.remember(summary="two")            # proposed
        proc = run(["export", "--db", self.db, "--out",
                    str(self.base / "out"), "--json"], self.base)
        self.assertEqual(
            json.loads(proc.stdout)["decisions"], 1,
        )

    def test_include_proposed_rides_the_cli(self):
        self.remember(summary="one", actor="human")
        self.remember(summary="two")            # proposed
        proc = run(["export", "--db", self.db, "--out",
                    str(self.base / "out"), "--include-proposed",
                    "--json"], self.base)
        self.assertEqual(
            json.loads(proc.stdout)["decisions"], 2,
        )


if __name__ == "__main__":
    unittest.main()
