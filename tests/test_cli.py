import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from media_pathologies import RECIPES
from media_pathologies.cli import main
from media_pathologies.engine import MediaPathologiesError, fact, holds
from media_pathologies.recipes import healthy


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "deep" / "out"

    def test_list_names_every_fixture(self):
        code, out, _ = run("list")
        self.assertEqual((code, [line.split()[0] for line in out.splitlines()]), (0, list(RECIPES)))

    def test_show_prints_the_command(self):
        code, out, _ = run("show", "truncated-tail")
        self.assertEqual(code, 0)
        self.assertIn("ffmpeg -hide_banner", out)
        self.assertIn("first 60% of the bytes", out)

    def test_generate_one_then_verify(self):
        code, out, _ = run("generate", "odd-sar", "-o", self.dir)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["odd-sar.mp4", "odd-sar.mp4.json"])
        self.assertEqual(run("verify", self.dir)[0], 0)
        self.assertEqual(run("verify", self.dir / "odd-sar.mp4")[0], 0)

    def test_verify_reports_wrong_and_missing_files(self):
        run("generate", "clean", "no-audio", "vfr", "-o", self.dir)
        os.replace(self.dir / "no-audio.mp4", self.dir / "clean.mp4")
        (self.dir / "vfr.mp4").unlink()
        code, out, _ = run("verify", self.dir)
        self.assertEqual(code, 1)
        self.assertIn("audio.count: expected eq 1, got 0", out)
        self.assertIn("file is missing", out)
        self.assertIn("0/3 match", out)

    def test_verify_json_passing_and_failing_dir(self):
        run("generate", "clean", "no-audio", "vfr", "-o", self.dir)
        code, out, _ = run("verify", self.dir, "--json")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(len(data), 3)
        self.assertTrue(all(item["ok"] and item["problems"] == [] for item in data))

        os.replace(self.dir / "no-audio.mp4", self.dir / "clean.mp4")
        (self.dir / "vfr.mp4").unlink()
        code, out, _ = run("verify", self.dir, "--json")
        self.assertEqual(code, 1)
        data = json.loads(out)
        by_file = {item["file"]: item for item in data}
        self.assertFalse(by_file["clean.mp4"]["ok"])
        self.assertTrue(any("audio.count" in p for p in by_file["clean.mp4"]["problems"]))
        self.assertFalse(by_file["vfr.mp4"]["ok"])
        self.assertTrue(any("file is missing" in p for p in by_file["vfr.mp4"]["problems"]))
        self.assertTrue(by_file["no-audio.mp4"]["ok"])

    def test_existing_files_are_kept_without_force(self):
        self.dir.mkdir(parents=True)
        (self.dir / "clean.mp4").write_text("mine")
        code, _, err = run("generate", "clean", "-o", self.dir)
        self.assertEqual((code, (self.dir / "clean.mp4").read_text()), (2, "mine"))
        self.assertIn("--force", err)
        self.assertEqual(run("generate", "clean", "-o", self.dir, "--force")[0], 0)

    def test_failed_build_leaves_nothing(self):
        code, _, err = run("generate", "clean", "-o", self.dir, "--ffmpeg", "false")
        self.assertEqual((code, list(self.dir.iterdir())), (2, []))
        self.assertIn("could not build clean", err)

    def test_usage_errors_exit_2(self):
        self.dir.mkdir(parents=True)
        (self.dir / "x.mp4").write_text("")
        (self.dir / "x.mp4.json").write_text("[]")
        for argv, text in (
            (("generate", "nope", "-o", self.dir), "unknown fixture"),
            (("show", "nope"), "unknown fixture"),
            (("generate", "clean", "-o", self.dir, "--ffmpeg", "/no/such"), "ffmpeg not found"),
            (("generate", "clean", "-o", self.dir / "x.mp4"), "cannot create"),
            (("verify", self.dir / "absent.mp4"), "no such file"),
            (("verify", self.dir / "x.mp4"), "cannot read sidecar"),
        ):
            with self.subTest(argv):
                code, _, err = run(*argv)
                self.assertEqual(code, 2)
                self.assertIn(text, err)

    def test_binary_from_environment(self):
        with mock.patch.dict(os.environ, {"FFMPEG": "/no/such"}):
            self.assertEqual(run("generate", "clean", "-o", self.dir)[0], 2)


class FactTest(unittest.TestCase):
    info = {"format": {"start_time": "-0.500000"},
            "streams": [{"codec_type": "audio", "channels": 1},
                        {"codec_type": "video", "side_data_list": [{"x": 1}, {"rotation": -90}]}]}

    def test_lookup(self):
        for path, want in (("format.start_time", "-0.500000"), ("audio.count", 1), ("subtitle.count", 0),
                           ("audio.0.channels", 1), ("audio.1.channels", None), ("audio.0.rotation", None),
                           ("video.0.rotation", -90)):
            self.assertEqual(fact(self.info, path), want, path)
        with self.assertRaises(MediaPathologiesError):
            fact(self.info, "video.width")

    def test_ops(self):
        def check(op, value, actual, tol=None):
            return holds({"op": op, "value": value, "tol": tol}, actual)
        self.assertTrue(check("eq", 60, "60"))
        self.assertFalse(check("eq", 60, None))
        self.assertTrue(check("eq", None, None))
        self.assertFalse(check("eq", None, 0))
        self.assertTrue(check("approx", -0.5, "-0.498", 0.005))
        self.assertFalse(check("approx", -0.5, "0.5", 0.005))
        self.assertFalse(check("lt", 60, "60"))
        with self.assertRaises(MediaPathologiesError):
            check("gt", 1, 2)

    def test_healthy_rejects_typos(self):
        with self.assertRaises(ValueError):
            healthy(video__0__widht=1)

    def test_recipe_table_is_consistent(self):
        self.assertEqual(len({r.file for r in RECIPES.values()}), len(RECIPES))
        for r in RECIPES.values():
            json.dumps([c.as_dict() for c in r.checks])
            self.assertTrue(r.checks or not r.opens, r.name)
