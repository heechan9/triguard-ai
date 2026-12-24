"""Exercise the CLI boundary without running any model fits."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import joint_review, joint_summary, missing_review, quality_lab, replay_io


class ReplayFiles(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.prior = self.root / "first.json"
        self.out = self.root / "retry.json"
        self.record = {"schema": quality_lab.SCHEMA, "summary": {"tp": 65, "metric": 0.0}}
        self.prior.write_text(json.dumps(self.record, indent=2), encoding="utf-8")

    def invoke(self, module, *extra):
        self.log = io.StringIO()
        argv = [module.__name__, "--out", str(self.out), "--verify", str(self.prior), *extra]
        with patch.object(sys, "argv", argv), redirect_stdout(self.log):
            module.main()

    def assert_unpublished(self):
        self.assertNotIn("PASS", self.log.getvalue())
        self.assertEqual(list(self.root.iterdir()), [self.prior])

    def test_invalid_input_stops_before_computation(self):
        for raw in ('{"gage":null,"gage":1}', r'{"runs":[{"id":1,"\u0069d":1}]}',
                    '{"v":NaN}', '{"v":1e999}', 'null', '[]', '{',
                    '{"v":1e-400}', '{"v":-1e-400}', '{"v":-0}',
                    '{"v":[0.10000000000000000001]}', '{"v":1.000000000000000001}',
                    '{"v":9007199254740993.0}', '{"v":1e-9999999999999999999999}'):
            self.prior.write_text(raw, encoding="utf-8")
            for module in (quality_lab, missing_review, joint_review):
                with self.subTest(raw=raw, module=module.__name__), patch.object(module, "study") as run:
                    with self.assertRaises(ValueError):
                        self.invoke(module)
                    run.assert_not_called()
                    self.assert_unpublished()
            with self.assertRaises(ValueError):
                joint_summary.audit(self.prior)

    def test_decimal_value_and_numeric_type_are_preserved(self):
        self.prior.write_text('{"v":[0.10,1e0,-0.00,5e-324,9007199254740993]}', encoding="utf-8")
        data = replay_io.read_replay(self.prior)
        self.assertEqual(replay_io.encoded(data), b'{"v":[0.1,1.0,-0.0,5e-324,9007199254740993]}')
        with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
            replay_io.check_lock({"value": 1}, {"value": 1.0})

    def test_prior_schema_requires_new_baseline(self):
        self.prior.write_text('{"schema":"triguard.synthetic.v1"}', encoding="utf-8")
        with patch.object(quality_lab, "study") as run, self.assertRaisesRegex(ValueError, "baseline"):
            self.invoke(quality_lab)
        run.assert_not_called()
        self.assert_unpublished()

    def test_mismatch_does_not_consume_output_name(self):
        for module in (quality_lab, missing_review, joint_review):
            for edit in ({"tp": 64}, {"metric": -0.0}, {"metric": 0}):
                bad = dict(self.record, summary={**self.record["summary"], **edit})
                with self.subTest(module=module.__name__, edit=edit), patch.object(module, "study", return_value=bad):
                    with self.assertRaisesRegex(ValueError, "REPLAY_MISMATCH"):
                        self.invoke(module)
                    self.assert_unpublished()
        # Summary-only result, prior formatted differently. An absent gage is not an error.
        with patch.object(quality_lab, "study", return_value=self.record):
            self.invoke(quality_lab)
        self.assertIn("EXACT_REPLAY_PASS", self.log.getvalue())
        self.assertEqual(self.out.read_bytes(), replay_io.encoded(self.record) + b"\n")

    def test_web_difference_cannot_print_partial_success(self):
        with patch.object(joint_review, "study", return_value=self.record), \
                patch.object(joint_summary, "web_bytes", return_value=b"wrong"):
            with self.assertRaisesRegex(ValueError, "Public examples"):
                self.invoke(joint_review, "--check-web")
        self.assert_unpublished()

    def test_writer_failure_or_concurrent_creation(self):
        publish_op = "rename" if os.name == "nt" else "link"
        with patch.object(joint_review, "study", return_value=self.record), \
                patch.object(os, publish_op, side_effect=OSError("cannot publish")):
            with self.assertRaisesRegex(OSError, "cannot publish"):
                self.invoke(joint_review)
        self.assert_unpublished()

        def competing_writer():
            self.out.write_bytes(b"keep me")
            return self.record

        with patch.object(quality_lab, "study", side_effect=competing_writer):
            with self.assertRaises(FileExistsError):
                self.invoke(quality_lab)
        self.assertNotIn("PASS", self.log.getvalue())
        self.assertEqual(self.out.read_bytes(), b"keep me")
        self.assertFalse(list(self.root.glob(".replay-*")))

    def test_cleanup_after_publication_does_not_turn_success_into_failure(self):
        # Windows rename consumes the temporary name. POSIX link leaves a second name.
        logs = self.assertNoLogs if os.name == "nt" else self.assertLogs
        with patch.object(quality_lab, "study", return_value=self.record), \
                patch.object(Path, "unlink", side_effect=PermissionError("busy")) as unlink, \
                logs("scripts.replay_io", level="WARNING") as captured:
            self.invoke(quality_lab)
        self.assertEqual(replay_io.read_replay(self.out), self.record)
        self.assertIn("EXACT_REPLAY_PASS", self.log.getvalue())
        if os.name == "nt":
            unlink.assert_not_called()
        else:
            self.assertIn("REPLAY_CLEANUP_WARNING", captured.output[0])
            temp, = self.root.glob(".replay-*")
            self.assertTrue(temp.samefile(self.out))
            temp.unlink()
            self.assertEqual(replay_io.read_replay(self.out), self.record)

    def test_cleanup_does_not_hide_the_original_publication_error(self):
        op = "rename" if os.name == "nt" else "link"
        with patch.object(quality_lab, "study", return_value=self.record), \
                patch.object(os, op, side_effect=FileExistsError("other writer")), \
                patch.object(Path, "unlink", side_effect=PermissionError("busy")), \
                self.assertLogs("scripts.replay_io", level="WARNING") as captured:
            with self.assertRaisesRegex(FileExistsError, "other writer"):
                self.invoke(quality_lab)
        self.assertIn("REPLAY_CLEANUP_WARNING", captured.output[0])
        self.assertFalse(self.out.exists())
        self.assertNotIn("PASS", self.log.getvalue())

    def test_gage_only_and_existing_output(self):
        argv = ["lab", "--grr", str(quality_lab.SAMPLE), "--out", str(self.out)]
        with patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()):
            quality_lab.main()
        record = replay_io.read_replay(self.out)
        self.assertEqual(record["scope"], "local_grr_only")
        self.assertEqual(record["gage"]["parts"], 10)
        with self.assertRaises(FileExistsError):
            replay_io.publish(self.out, self.record)
        self.assertEqual(replay_io.read_replay(self.out), record)
        self.assertFalse(list(self.root.glob(".replay-*")))


if __name__ == "__main__":
    unittest.main()
