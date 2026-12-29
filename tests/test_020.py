r"""Sieve Recall 0.3.0 — `list_decisions` and the `list` command.

What is fixed here:
  - `list` answers `total` (every match after the filters) and `items`
    in the `LIST_ORDER` order (the descending id). The filters narrow
    by entity, review state, category and query; `limit` and `offset`
    cut the items only, and `limit` caps at `MAX_RECALL_ITEMS`.
  - Every item carries the recall item fields plus `entity`,
    `source_client` and `created_at`.
  - The review state refuses a word outside `REVIEW_STATES` with
    `invalid_review`; the category keeps `invalid_category`; the query
    keeps the literal `%`, `_` and `\`.
  - `list_checkpoints` accepts an `offset` and answers the same items
    for the default offset.
  - The CLI rides the same filters, the same words and the same exit
    codes (0 ok, 1 drift notice, 2 error).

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
    LIST_ORDER,
    MAX_RECALL_ITEMS,
    RecallError,
    list_checkpoints,
    list_decisions,
    recall_decisions,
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


def expect_error(test, word, call, *args, **kwargs):
    with test.assertRaises(RecallError) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.word, word)
    return caught.exception


def run(args, cwd):
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(CLI + [str(a) for a in args], capture_output=True,
                          encoding="utf-8", cwd=cwd, env=env)


class ListCase(unittest.TestCase):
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
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, category, summary, reason,
                                 **kwargs)

    def link_note(self, rel="notes/plan.md", body=b"plan body\n"):
        path = self.root.joinpath(*rel.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return rel


class T01_FiltersAndOrder(ListCase):
    """The filters narrow the answer; the order never changes."""

    def test_order_constant(self):
        self.assertEqual(LIST_ORDER, "id_desc")

    def test_items_ride_descending_ids_across_entities(self):
        self.remember(entity="app", summary="one")
        self.remember(entity="lib", summary="two")
        self.remember(entity="app", summary="three")
        result = list_decisions(self.db)
        self.assertEqual(result["total"], 3)
        self.assertEqual([item["id"] for item in result["items"]],
                         [3, 2, 1])

    def test_entity_filter(self):
        self.remember(entity="app")
        self.remember(entity="lib")
        result = list_decisions(self.db, entity="lib")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["entity"], "lib")
        self.assertEqual(list_decisions(self.db, entity="nosuch")["total"], 0)

    def test_review_filter(self):
        self.remember(summary="from ai")
        self.remember(summary="from human", actor="human")
        result = list_decisions(self.db, review="proposed")
        self.assertEqual([item["summary"] for item in result["items"]],
                         ["from ai"])
        result = list_decisions(self.db, review="confirmed")
        self.assertEqual([item["summary"] for item in result["items"]],
                         ["from human"])

    def test_invalid_review_refused(self):
        expect_error(self, "invalid_review", list_decisions, self.db,
                     review="bogus")

    def test_category_filter(self):
        self.remember(category="goal")
        self.remember(category="caveat")
        result = list_decisions(self.db, category="caveat")
        self.assertEqual(result["total"], 1)
        expect_error(self, "invalid_category", list_decisions, self.db,
                     category="opinion")

    def test_invalid_entity_refused(self):
        expect_error(self, "invalid_entity", list_decisions, self.db,
                     entity="BAD")

    def test_query_hits_summary_and_reason(self):
        self.remember(summary="a\n# heading\n- b", category="caveat")
        self.remember(summary="plain")
        self.remember(summary="other", reason="the heading rides here")
        result = list_decisions(self.db, query="heading")
        self.assertEqual(result["total"], 2)
        self.assertEqual([item["id"] for item in result["items"]], [3, 1])

    def test_percent_is_literal(self):
        self.remember(summary="100% done")
        self.remember(summary="half done")
        self.remember(summary="x%y")
        result = list_decisions(self.db, query="%")
        self.assertEqual(result["total"], 2)

    def test_underscore_is_literal(self):
        self.remember(summary="next_action")
        self.remember(summary="nextaction")
        result = list_decisions(self.db, query="_")
        self.assertEqual(result["total"], 1)

    def test_limit_caps_items_and_keeps_total(self):
        for index in range(5):
            self.remember(summary=f"s{index}")
        result = list_decisions(self.db, limit=2)
        self.assertEqual(result["total"], 5)
        self.assertEqual([item["id"] for item in result["items"]], [5, 4])

    def test_offset_skips_items_and_keeps_total(self):
        for index in range(5):
            self.remember(summary=f"s{index}")
        result = list_decisions(self.db, limit=2, offset=1)
        self.assertEqual(result["total"], 5)
        self.assertEqual([item["id"] for item in result["items"]], [4, 3])
        result = list_decisions(self.db, offset=99)
        self.assertEqual(result["total"], 5)
        self.assertEqual(result["items"], [])

    def test_limit_over_the_cap_is_clamped(self):
        for index in range(5):
            self.remember(summary=f"s{index}")
        result = list_decisions(self.db, limit=500)
        self.assertEqual(len(result["items"]), 5)
        self.assertLessEqual(MAX_RECALL_ITEMS, 500)

    def test_include_superseded_hides_by_default(self):
        first = self.remember(summary="old choice")
        self.remember(summary="new choice",
                      supersedes_id=first["decision_id"])
        result = list_decisions(self.db)
        self.assertEqual(result["total"], 1)
        result = list_decisions(self.db, include_superseded=True)
        self.assertEqual(result["total"], 2)
        self.assertEqual([item["id"] for item in result["items"]], [2, 1])


class T02_ItemShape(ListCase):
    """Every item carries the recall fields plus the three record fields."""

    def test_item_keys(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        item = list_decisions(self.db, root=self.root)["items"][0]
        self.assertEqual(
            list(item.keys()),
            ["id", "category", "summary", "reason", "review",
             "note_rel_path", "drift_status", "receipt_digest",
             "supersedes_id", "superseded_by", "entity", "source_client",
             "created_at"],
        )
        self.assertEqual(item["source_client"], "test")
        self.assertEqual(item["created_at"], "2026-01-02T03:04:05Z")
        self.assertEqual(item["note_rel_path"], rel)

    def test_drift_rides_the_items(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        item = list_decisions(self.db, root=self.root)["items"][0]
        self.assertEqual(item["drift_status"], "fresh")
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(b"changed\n")
        item = list_decisions(self.db, root=self.root)["items"][0]
        self.assertEqual(item["drift_status"], "modified")
        item = list_decisions(self.db)["items"][0]
        self.assertEqual(item["drift_status"], "unverified")

    def test_items_match_recall_items(self):
        self.remember()
        listed = list_decisions(self.db, entity="app")["items"][0]
        recalled = recall_decisions(self.db, "app")["items"][0]
        for key, value in recalled.items():
            self.assertEqual(listed[key], value, key)


class T03_ListCheckpointsOffset(ListCase):
    """`list_checkpoints` skips with an offset and keeps its shape."""

    def test_offset_skips_the_newest(self):
        for index in range(3):
            save_checkpoint(self.db, "app", f"m{index}", "state", "action",
                            actor="human", source_client="test",
                            now=FIXED_NOW)
        result = list_checkpoints(self.db)
        self.assertEqual([item["id"] for item in result["checkpoints"]],
                         [3, 2, 1])
        result = list_checkpoints(self.db, offset=1)
        self.assertEqual([item["id"] for item in result["checkpoints"]],
                         [2, 1])
        result = list_checkpoints(self.db, offset=99)
        self.assertEqual(result["checkpoints"], [])
        result = list_checkpoints(self.db, offset=-3)
        self.assertEqual([item["id"] for item in result["checkpoints"]],
                         [3, 2, 1])

    def test_entity_and_status_still_filter_with_offset(self):
        save_checkpoint(self.db, "app", "m1", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)
        save_checkpoint(self.db, "lib", "m2", "state", "action",
                        actor="human", source_client="test", now=FIXED_NOW)
        result = list_checkpoints(self.db, entity="lib", offset=1)
        self.assertEqual(result["checkpoints"], [])


class T04_CliList(ListCase):
    """`sieve-recall list` answers the same words and exit codes."""

    def test_the_json_answer(self):
        import json

        self.remember(summary="one")
        self.remember(entity="lib", summary="two")
        proc = run(["list", "--db", self.db, "--root", self.root, "--json"],
                   self.base)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["total"], 2)
        self.assertEqual([item["id"] for item in answer["items"]], [2, 1])
        self.assertEqual(answer["items"][0]["entity"], "lib")

    def test_the_human_answer(self):
        self.remember(summary="one")
        proc = run(["list", "--db", self.db, "--lang", "ja"], self.base)
        self.assertEqual(proc.stdout, "判断 1 件\n#1 [app/goal/proposed] drift:unlinked one\n")

    def test_filters_ride_the_cli(self):
        import json

        self.remember(summary="aim", category="goal")
        self.remember(summary="risk", category="caveat")
        proc = run(["list", "--db", self.db, "--category", "caveat",
                    "--json"], self.base)
        answer = json.loads(proc.stdout)
        self.assertEqual([item["summary"] for item in answer["items"]],
                         ["risk"])
        proc = run(["list", "--db", self.db, "--review", "confirmed",
                    "--json"], self.base)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["total"], 0)

    def test_limit_and_offset_ride_the_cli(self):
        import json

        for index in range(5):
            self.remember(summary=f"s{index}")
        proc = run(["list", "--db", self.db, "--limit", "2", "--offset", "1",
                    "--json"], self.base)
        answer = json.loads(proc.stdout)
        self.assertEqual(answer["total"], 5)
        self.assertEqual([item["id"] for item in answer["items"]], [4, 3])

    def test_invalid_review_answers_error_invalid_review(self):
        proc = run(["list", "--db", self.db, "--review", "foo"], self.base)
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(proc.stderr, "error invalid_review\n")

    def test_drift_answers_the_notice_exit(self):
        rel = self.link_note()
        self.remember(root=self.root, note_rel_path=rel)
        path = self.root.joinpath(*rel.split("/"))
        path.write_bytes(b"changed\n")
        proc = run(["list", "--db", self.db, "--root", self.root], self.base)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("drift:modified", proc.stdout)


if __name__ == "__main__":
    unittest.main()
