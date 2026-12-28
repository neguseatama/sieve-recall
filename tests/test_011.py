"""Sieve Recall 0.1.0 — the write pipeline for stored text.

What is fixed here:
  - Hidden characters come off first (zero width spaces, word joiners,
    soft hyphens, bidirectional controls, tag characters); the zero width
    joiner and the variation selectors stay.
  - Secret shapes are masked: private key blocks, provider tokens of 20
    characters or more, JWTs, and hexadecimal runs of 40 characters or
    more.
  - Personal data is masked through sieve-redact (the six built-in
    detectors, label style).
  - The database never holds the unmasked bytes of any masked value.
  - The limits answer `too_long` and `empty_text`, and a refused write
    leaves the row count unchanged.

Conventions:
    - One database per test, written under a temporary directory.
    - `now` is fixed; no test reads the clock.
"""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sieve_recall import (  # noqa: E402
    MAX_TEXT_CHARS,
    RecallError,
    remember_decision,
    save_checkpoint,
)

FIXED_NOW = lambda: "2026-01-02T03:04:05Z"  # noqa: E731

PII_SAMPLE = (
    "連絡は a@example.com か 090-1234-5678 まで。"
    "カード 4111 1111 1111 1111。〒100-0001 ok"
)


def expect_error(test, word, call, *args, **kwargs):
    with test.assertRaises(RecallError) as caught:
        call(*args, **kwargs)
    test.assertEqual(caught.exception.word, word)
    return caught.exception


class PipelineCase(unittest.TestCase):
    """Shared database for the pipeline tests."""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.db = str(Path(self._td.name) / "memory.db")

    def remember(self, summary="s", reason="r", entity="proj-1", **kwargs):
        kwargs.setdefault("actor", "ai")
        kwargs.setdefault("source_client", "test")
        kwargs.setdefault("now", FIXED_NOW)
        return remember_decision(self.db, entity, "goal", summary, reason, **kwargs)

    def row_count(self):
        if not Path(self.db).exists():
            return 0
        conn = sqlite3.connect(self.db)
        try:
            tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master"
                " WHERE type = 'table' AND name = 'decisions'"
            ).fetchone()[0]
            if not tables:
                return 0
            return conn.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
        finally:
            conn.close()

    def stored_summary(self):
        conn = sqlite3.connect(self.db)
        try:
            return [
                row[0]
                for row in conn.execute(
                    "SELECT summary FROM decisions ORDER BY id DESC LIMIT 1"
                )
            ]
        finally:
            conn.close()

    def database_bytes(self):
        return Path(self.db).read_bytes()


class T01_HiddenCharacters(PipelineCase):
    """Hidden characters come off; the joiner and the selectors stay."""

    def test_zero_width_and_controls_removed(self):
        result = self.remember(summary="a\u200bb\u202ec", reason="r")
        self.assertEqual(result["hidden_removed"], 2)
        self.assertEqual(result["redaction_count"], 0)
        self.assertEqual(self.stored_summary(), ["abc"])

    def test_word_joiner_bom_and_soft_hyphen_removed(self):
        result = self.remember(summary="\u2060x\uFEFFy\u00ADz", reason="r")
        self.assertEqual(result["hidden_removed"], 3)
        self.assertEqual(self.stored_summary(), ["xyz"])

    def test_bidi_and_tag_characters_removed(self):
        text = "a\u202Ab\u2066c\u2069d\U000E0001e"
        result = self.remember(summary=text, reason="r")
        self.assertEqual(result["hidden_removed"], 4)
        self.assertEqual(self.stored_summary(), ["abcde"])

    def test_zero_width_joiner_stays(self):
        family = "👨\u200d👩\u200d👧\u200d👦"
        self.remember(summary=family, reason="r")
        self.assertEqual(self.stored_summary(), [family])

    def test_variation_selectors_stay(self):
        keycap = "1\uFE0F\u20E3"
        self.remember(summary=f"key {keycap} ok", reason="r")
        self.assertEqual(self.stored_summary(), [f"key {keycap} ok"])


class T02_SecretShapes(PipelineCase):
    """Secret-shaped strings are masked with [REDACTED]."""

    def test_provider_token_masked(self):
        token = "ghp_" + "A1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"
        result = self.remember(summary=f"Key is {token}", reason="r")
        self.assertEqual(result["redaction_count"], 1)
        self.assertEqual(self.stored_summary(), ["Key is [REDACTED]"])
        self.assertNotIn(token.encode("utf-8"), self.database_bytes())

    def test_short_provider_token_stays(self):
        self.remember(summary="prefix sk-123 stays", reason="r")
        self.assertEqual(self.stored_summary(), ["prefix sk-123 stays"])
        self.assertEqual(self.row_count(), 1)

    def test_openai_and_aws_and_google_shapes(self):
        cases = [
            ("sk-" + "a" * 20, 1),
            ("AKIA" + "2" * 16, 1),
            ("AIza" + "z" * 5, 0),
            ("xoxb-" + "9" * 16, 1),
            ("github_pat_" + "f" * 9, 1),
        ]
        for token, masks in cases:
            result = self.remember(summary=f"tok {token}", reason="r")
            self.assertEqual(result["redaction_count"], masks, token)

    def test_jwt_masked(self):
        jwt = (
            "eyJhbGciOiJIUzI1NiJ9."
            "eyJzdWIiOiIxMjM0NSJ9."
            "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        )
        result = self.remember(summary=f"bearer {jwt}", reason="r")
        self.assertEqual(result["redaction_count"], 1)
        self.assertNotIn(jwt.encode("utf-8"), self.database_bytes())

    def test_long_hex_run_masked(self):
        run = "d" * 40
        result = self.remember(summary=f"sha {run}", reason="r")
        self.assertEqual(result["redaction_count"], 1)
        self.assertNotIn(run.encode("utf-8"), self.database_bytes())

    def test_short_hex_run_stays(self):
        short = "abcdef1234"
        self.remember(summary=f"sha {short}", reason="r")
        self.assertEqual(self.stored_summary(), [f"sha {short}"])

    def test_private_key_block_masked(self):
        block = (
            "-----BEGIN RSA PRIVATE KEY-----\n"
            "MIICXgIBAAKBgQDw\n"
            "line two of the key material\n"
            "-----END RSA PRIVATE KEY-----\n"
        )
        result = self.remember(summary=f"key:\n{block}", reason="r")
        self.assertEqual(result["redaction_count"], 1)
        self.assertNotIn(b"MIICXgIBAAKBgQDw", self.database_bytes())
        self.assertNotIn(b"BEGIN RSA", self.database_bytes())

    def test_counts_over_two_fields_add_up(self):
        token = "ghp_" + "A1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"
        result = self.remember(summary=f"a@example.com {token}",
                               reason="b@example.org")
        self.assertEqual(result["redaction_count"], 3)


class T03_PersonalData(PipelineCase):
    """The six built-in detectors ride sieve-redact in the label style."""

    def test_the_full_sample_masks_four_items(self):
        result = self.remember(summary=PII_SAMPLE, reason="ok")
        self.assertEqual(result["redaction_count"], 4)
        stored = self.stored_summary()[0]
        self.assertEqual(
            stored,
            "連絡は [REDACTED]1 か [REDACTED]2 まで。"
            "カード [REDACTED]3。〒[REDACTED]4 ok",
        )

    def test_one_address(self):
        result = self.remember(summary="連絡は a@example.com まで", reason="r")
        self.assertEqual(result["redaction_count"], 1)
        self.assertEqual(self.stored_summary(), ["連絡は [REDACTED]1 まで"])

    def test_the_database_holds_no_address_bytes(self):
        self.remember(summary="連絡は a@example.com まで", reason="r")
        self.assertNotIn(b"example.com", self.database_bytes())


class T04_Limits(PipelineCase):
    """The length limit and the empty rule refuse the write."""

    def test_401_characters_refused(self):
        expect_error(self, "too_long", self.remember, summary="x" * 401)
        self.assertEqual(self.row_count(), 0)

    def test_400_characters_accepted(self):
        result = self.remember(summary="x" * MAX_TEXT_CHARS, reason="r")
        self.assertEqual(result["status"], "recorded")
        self.assertEqual(self.row_count(), 1)

    def test_whitespace_only_refused(self):
        expect_error(self, "empty_text", self.remember, summary=" \u3000\t")
        self.assertEqual(self.row_count(), 0)

    def test_hidden_only_text_refused(self):
        expect_error(self, "empty_text", self.remember, summary="\u200b\u200b")
        self.assertEqual(self.row_count(), 0)

    def test_refused_reason_leaves_no_row(self):
        expect_error(self, "too_long", self.remember, reason="x" * 401)
        self.assertEqual(self.row_count(), 0)

    def test_checkpoint_fields_carry_the_same_limit(self):
        expect_error(
            self, "too_long", save_checkpoint,
            self.db, "proj-1", "day-1", "x" * 401, "action",
            actor="ai", source_client="test", now=FIXED_NOW,
        )
        expect_error(
            self, "empty_text", save_checkpoint,
            self.db, "proj-1", "day-1", "state", "  ",
            actor="ai", source_client="test", now=FIXED_NOW,
        )

    def test_refused_write_never_creates_the_database(self):
        expect_error(self, "too_long", self.remember, summary="x" * 401)
        self.assertFalse(Path(self.db).exists())

    def test_error_messages_never_carry_the_text(self):
        secret = "ghp_" + "A1b2c3d4e5f6g7h8i9j0k1l2m3n4o5p6q7r8"
        exc = expect_error(
            self, "too_long", self.remember, summary="x" * 401 + secret,
        )
        self.assertNotIn("x" * 20, str(exc))
        self.assertNotIn(secret, str(exc))
        exc = expect_error(self, "empty_text", self.remember, summary="   ")
        self.assertNotIn("secret", str(exc).lower())


class T05_MaskedFormsAreStable(PipelineCase):
    """The stored text is the processed text, byte for byte."""

    def test_mixed_pipeline_order(self):
        text = "a\u200b@example.com " + "f" * 42
        result = self.remember(summary=text, reason="r")
        self.assertEqual(result["hidden_removed"], 1)
        self.assertEqual(result["redaction_count"], 2)
        stored = self.stored_summary()[0]
        self.assertEqual(stored, "[REDACTED]1 [REDACTED]")
        self.assertNotIn("f" * 42, stored)
        self.assertNotIn(b"example.com", self.database_bytes())

    def test_emoji_text_passes_unchanged(self):
        text = "判断 \U0001F680 は残す"
        self.remember(summary=text, reason="r")
        self.assertEqual(self.stored_summary(), [text])


if __name__ == "__main__":
    unittest.main()
