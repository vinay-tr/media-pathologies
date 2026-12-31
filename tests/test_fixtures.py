"""Builds every fixture with the real ffmpeg and checks it with the real ffprobe."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from media_pathologies import RECIPES, generate, verify
from media_pathologies.engine import fact, find_tool, holds, probe, sidecar_path


def ffmpeg(*args):
    return subprocess.run([find_tool("ffmpeg"), "-v", "error", "-nostdin", "-y", *map(str, args)],
                          capture_output=True, text=True)


def frames(path, entries):
    out = subprocess.run([find_tool("ffprobe"), "-v", "error", "-select_streams", "v", "-show_entries",
                          f"frame={entries}", "-of", "json", str(path)], capture_output=True, text=True).stdout
    return json.loads(out)["frames"]


class Built(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(tmp.name)
        generate(cls.dir)

    def path(self, name):
        return self.dir / RECIPES[name].file

    def sidecar(self, name):
        return json.loads(sidecar_path(self.path(name)).read_text())


class SidecarTest(Built):
    """One generated test per fixture is added below."""

    def test_only_fixtures_and_sidecars_are_left_behind(self):
        want = {r.file for r in RECIPES.values()}
        want |= {f"{f}.json" for f in want}
        self.assertEqual({p.name for p in self.dir.iterdir()}, want)

    def test_files_are_small(self):
        for name in RECIPES:
            self.assertLess(self.path(name).stat().st_size, 1_000_000, name)


def _matches(name):
    def test(self):
        self.assertEqual(verify(self.path(name)), [])
    return test


def _differs_from_clean(name):
    def test(self):
        spec = self.sidecar(name)
        if not spec["opens"]:
            self.assertTrue(probe(self.path("clean"))[0])
            return
        marked = [c for c in spec["expect"] if c["defect"]]
        self.assertTrue(marked, "no fact is marked as the defect")
        clean = probe(self.path("clean"))[1]
        for check in marked:
            self.assertFalse(holds(check, fact(clean, check["fact"])), f"a healthy file also passes {check}")
    return test


for _name in RECIPES:
    _id = _name.replace("-", "_")
    setattr(SidecarTest, f"test_{_id}_matches_its_sidecar", _matches(_name))
    if _name not in ("clean", "concat-a"):  # these two are healthy on purpose
        setattr(SidecarTest, f"test_{_id}_defect_is_absent_from_clean", _differs_from_clean(_name))


class TrapTest(Built):
    """The 'trap' sentences are claims, so each one that can be run is run."""

    def test_vfr_frame_index_is_not_time(self):
        times = [float(f["pts_time"]) for f in frames(self.path("vfr"), "pts_time")]
        gaps = {round(b - a, 2) for a, b in zip(times, times[1:])}
        self.assertEqual(gaps, {0.03, 0.1})
        self.assertGreater(times[-1], len(times) / 30)

    def test_rotation_decodes_upright(self):
        ffmpeg("-i", self.path("rotation"), "-frames:v", "1", self.dir / "frame.png")
        self.addCleanup((self.dir / "frame.png").unlink)
        info = probe(self.dir / "frame.png")[1]
        self.assertEqual((fact(info, "video.0.width"), fact(info, "video.0.height")), (240, 320))

    def test_interlaced_frames_are_flagged(self):
        got = {(f["interlaced_frame"], f["top_field_first"])
               for f in frames(self.path("interlaced"), "interlaced_frame,top_field_first")}
        self.assertEqual(got, {(1, 1)})

    def test_mono_right_channel_is_silence_not_an_error(self):
        done = ffmpeg("-loglevel", "info", "-i", self.path("mono-audio"), "-vn",
                      "-af", "pan=mono|c0=c1,volumedetect", "-f", "null", "-")
        self.assertEqual(done.returncode, 0)
        self.assertIn("max_volume: -91.0 dB", done.stderr)

    def test_default_mapping_drops_one_audio_track(self):
        src = self.path("two-audio-tracks")
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "auto-map.mp4"
            self.assertEqual(fact(probe(src)[1], "audio.count"), 2)
            done = ffmpeg("-i", src, "-c", "copy", output)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(fact(probe(output)[1], "audio.count"), 1)

    def test_no_audio_breaks_map(self):
        self.assertNotEqual(ffmpeg("-i", self.path("no-audio"), "-map", "0:a", "-f", "null", "-").returncode, 0)

    def test_concat_copy_succeeds_and_is_wrong(self):
        listing = self.dir / "pair.txt"
        joined = self.dir / "joined.mp4"
        listing.write_text("file concat-a.mp4\nfile concat-b.mp4\n")
        self.addCleanup(joined.unlink, missing_ok=True)
        self.addCleanup(listing.unlink)
        self.assertEqual(ffmpeg("-f", "concat", "-i", listing, "-c", "copy", joined).returncode, 0)
        self.assertLess(float(fact(probe(joined)[1], "video.0.duration")), 3.9)
        self.assertEqual({f["width"] for f in frames(joined, "width")}, {320, 640})

    def test_truncated_tail_still_claims_full_length(self):
        opened, info, _ = probe(self.path("truncated-tail"))
        self.assertTrue(opened)
        self.assertEqual(int(fact(info, "video.0.nb_frames")), 60)

    def test_truncated_no_moov_error(self):
        self.assertIn("moov atom not found", probe(self.path("truncated-no-moov"))[2])


class ReproducibleTest(unittest.TestCase):
    def test_same_ffmpeg_gives_same_bytes(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            generate(a)
            generate(b)
            for p in Path(a).iterdir():
                self.assertEqual(p.read_bytes(), (Path(b) / p.name).read_bytes(), p.name)
