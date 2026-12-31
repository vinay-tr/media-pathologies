# media-pathologies

Generate small video files that are broken in known ways, each with a JSON sidecar of the facts `ffprobe` must report.

For people who write code that reads video (upload pipelines, editors, transcoders, players) and want to test it on more than one tidy MP4.

```console
$ python3 -m media_pathologies list
clean              Healthy control: 320x240, 30 fps, H.264 + stereo AAC, 2 s
vfr                Variable frame rate: 30 fps for 1 s, then 10 fps for 1 s
rotation           Display matrix of -90 degrees, like a phone clip held upright
odd-sar            Non-square pixels: sample aspect ratio 8:9
ten-bit            10-bit 4:2:0 H.264 (High 10 profile)
interlaced         Interlaced, top field first: two moments in time woven into each frame
mono-audio         The only audio track has a single channel
no-audio           No audio track at all (not a silent one)
negative-start     Audio starts at -0.5 s, video at 0
bframe-delay       B-frame reordering delay left visible: no edit list to hide it
concat-a           First half of a pair that must not be stream-copied together
concat-b           Second half: different size, frame rate, sample rate and channel count
truncated-tail     Index at the front, last 40% of the bytes missing
truncated-no-moov  Index at the end, and the end is missing, like a recording that was killed
```

All 14 files plus sidecars come to about 2 MB.

## Install and run

You need Python 3.12 or newer and `ffmpeg` and `ffprobe` with libx264. There are no Python dependencies.

```sh
git clone https://github.com/vinay-tr/media-pathologies
cd media-pathologies
python3 -m media_pathologies generate -o fixtures
python3 -m media_pathologies verify fixtures
```

The last line should end with `14/14 match their sidecars`.

To get a `media-pathologies` command, run `pip install .` in the clone. It is not on PyPI.

If ffmpeg is not on your `PATH`, set `FFMPEG` and `FFPROBE` to the binaries, or pass `--ffmpeg` to `generate` and `--ffprobe` to `verify`.

Run the tests:

```sh
python3 -m unittest
```

## Examples

### See why a fixture is a problem

`show` prints the trap and the ffmpeg command behind the file:

```console
$ python3 -m media_pathologies show truncated-tail
truncated-tail: Index at the front, last 40% of the bytes missing
Trap: ffprobe exits 0 and still reports the full 2 s and 60 frames. Only counting packets shows the loss.
...
```

### Use the fixtures in your own tests

This test fails, because the function under test makes the classic mistake with variable frame rate:

```python
import json, subprocess, tempfile, unittest
from media_pathologies import generate

def duration(path):  # the code under test
    out = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0",
                          "-show_streams", "-of", "json", path], capture_output=True, text=True).stdout
    stream = json.loads(out)["streams"][0]
    num, den = map(int, stream["r_frame_rate"].split("/"))
    return int(stream["nb_read_packets"]) * den / num

class DurationTest(unittest.TestCase):
    def test_durations(self):
        with tempfile.TemporaryDirectory() as d:
            for path in generate(d, ["clean", "vfr"]):
                with self.subTest(path.name):
                    self.assertAlmostEqual(duration(path), 2.0, delta=0.1)

unittest.main()
```

It passes on `clean.mp4` and reports `1.3333333333333333 != 2.0` on `vfr.mp4`.

### Read the sidecar from any language

`rotation.mp4.json` (shortened):

```json
{
  "schema": 1,
  "name": "rotation",
  "file": "rotation.mp4",
  "trap": "Stored size is 320x240, but players and ffmpeg's decoder show 240x320.",
  "opens": true,
  "expect": [
    { "fact": "video.0.width", "op": "eq", "value": 320, "defect": false },
    { "fact": "video.0.rotation", "op": "eq", "value": -90, "defect": true }
  ]
}
```

- `opens` is `false` when `ffprobe` must refuse the file.
- `fact` is `format.<key>`, `<type>.count` or `<type>.<n>.<key>`, using ffprobe's own key names. `video.<n>.rotation` is read from the display matrix.
- `op` is `eq`, `approx` (within `tol`) or `lt`. An `eq` with `null` means the key is absent.
- `defect` marks the facts that make the file pathological. A healthy file fails them.
- `ffprobe_args` and `generated` record how to probe the file and how it was made, including its SHA-256.

`verify` exits 0 if everything matches, 1 if something does not, and 2 on a usage error. Pass `--json` to print one JSON array (`[{"file": "...", "ok": true, "problems": []}]`) instead of text.

## Why it exists

Many projects have a private script that makes one or two awkward clips. The nearest thing I found is the fixture script inside [mattppal/mcut](https://github.com/mattppal/mcut/pull/70). It covers variable frame rate, rotation, missing audio, truncation and several cases this tool does not, such as 5.1 audio and seeded byte flips. It is part of that project's repository and runs with Bun.

This one differs in three ways:

- It is a standalone command with no dependencies beyond Python and ffmpeg.
- Every file has its own sidecar, and the expected facts are written by hand, not copied from ffprobe.
- It adds odd pixel aspect ratio, interlacing, negative start time, visible B-frame delay and a mismatched concat pair.

If you want real files from real devices, use a sample collection instead. These are synthetic, and each one isolates a single problem.

## Gotchas

- **Tested on Linux only**, with ffmpeg 9.0.1 and 6.1.1. Older versions may lack options used here, such as `-display_rotation`.
- **Files are repeatable, not universal.** The same ffmpeg build gives identical bytes. A different build gives different bytes with the same expected facts. Compare facts, not hashes, across machines.
- **The truncated files are cut by proportion**, so the sidecar says "fewer than 60 packets", not an exact count.
- **`negative-start` is a `.mkv` with PCM audio.** ffmpeg hides a negative start in MP4 behind an edit list, and ffprobe then reports 0.
- **`generate` never overwrites** unless you pass `--force`.

## License

MIT
