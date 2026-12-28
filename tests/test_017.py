"""Sieve Recall 0.1.0 — concurrent writes from two processes.

What is fixed here:
  - Two processes that write 50 decisions each end with 100 decisions and
    no `database is locked` answer. The judge is the row count; no test
    measures time.

Conventions:
    - One database per run, written under a temporary directory.
    - The writer helper rides a fixed `now`, so the run answers the same
      rows on every run.
"""

import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

WRITER = """import sys
sys.path.insert(0, sys.argv[2])
from sieve_recall import remember_decision

def fixed_now():
    return "2026-01-02T03:04:05Z"

for index in range(50):
    remember_decision(sys.argv[1], "proj-1", "goal",
                      "summary " + str(index), "reason",
                      actor="ai", source_client="load", now=fixed_now)
"""


class T01_ConcurrentWrites(unittest.TestCase):
    """Two processes write 50 decisions each; the count is 100."""

    def test_two_processes_write_one_hundred_rows(self):
        with tempfile.TemporaryDirectory() as td:
            helper = Path(td) / "writer.py"
            helper.write_text(WRITER, encoding="utf-8")
            db = str(Path(td) / "memory.db")
            env = dict(os.environ)
            env["PYTHONUTF8"] = "1"
            procs = [
                subprocess.Popen(
                    [sys.executable, str(helper), db, str(REPO)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                )
                for _ in range(2)
            ]
            results = [proc.communicate() for proc in procs]
            for proc, (out, err) in zip(procs, results):
                self.assertEqual(proc.returncode, 0,
                                 err.decode("utf-8", "replace"))
                self.assertNotIn(b"database is locked", err)
                self.assertNotIn(b"database is locked", out)
            conn = sqlite3.connect(db)
            try:
                count = conn.execute(
                    "SELECT COUNT(*) FROM decisions"
                ).fetchone()[0]
                entities = conn.execute(
                    "SELECT COUNT(DISTINCT entity) FROM decisions"
                ).fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(count, 100)
            self.assertEqual(entities, 1)

    def test_the_writer_helper_alone_writes_fifty(self):
        with tempfile.TemporaryDirectory() as td:
            helper = Path(td) / "writer.py"
            helper.write_text(WRITER, encoding="utf-8")
            db = str(Path(td) / "memory.db")
            env = dict(os.environ)
            env["PYTHONUTF8"] = "1"
            proc = subprocess.run(
                [sys.executable, str(helper), db, str(REPO)],
                capture_output=True, env=env,
            )
            self.assertEqual(proc.returncode, 0,
                             proc.stderr.decode("utf-8", "replace"))
            conn = sqlite3.connect(db)
            try:
                count = conn.execute(
                    "SELECT COUNT(*) FROM decisions"
                ).fetchone()[0]
            finally:
                conn.close()
            self.assertEqual(count, 50)


if __name__ == "__main__":
    unittest.main()
