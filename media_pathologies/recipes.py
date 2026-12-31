"""The fixture table. Each recipe is data: how to build one file, and what ffprobe must say.

Expected facts are written by hand. Never fill them in by copying ffprobe output without
being able to explain the number, or the tests would only prove that ffprobe equals itself.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Check:
    fact: str  # e.g. "video.0.width", "audio.count", "format.start_time"
    op: str  # eq | approx | lt
    value: object
    tol: float | None = None  # approx only
    defect: bool = False  # True: this fact IS the pathology, a healthy file fails it

    def as_dict(self):
        d = {"fact": self.fact, "op": self.op, "value": self.value}
        if self.tol is not None:
            d["tol"] = self.tol
        d["defect"] = self.defect
        return d


@dataclass(frozen=True)
class Recipe:
    name: str
    file: str
    summary: str
    trap: str  # what naive code gets wrong
    args: tuple  # ffmpeg arguments between the global flags and the output path
    checks: tuple = ()
    opens: bool = True  # False: ffprobe must refuse the file
    keep: float | None = None  # keep only this fraction of the bytes, cutting the tail


def eq(fact, value, defect=False):
    return Check(fact, "eq", value, defect=defect)


def approx(fact, value, tol=0.005, defect=False):
    return Check(fact, "approx", value, tol, defect)


def lt(fact, value, defect=False):
    return Check(fact, "lt", value, defect=defect)


def source(size="320x240", rate=30, sample_rate=48000, audio_seconds=2, audio=True,
           video_input=(), audio_input=()):
    args = (*video_input, "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}:duration=2")
    if audio:
        args += (*audio_input, "-f", "lavfi", "-i",
                 f"sine=frequency=440:sample_rate={sample_rate}:duration={audio_seconds}")
    return args


def h264(*extra, pix_fmt="yuv420p"):
    return ("-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", pix_fmt, *extra)


AAC = ("-c:a", "aac", "-b:a", "96k", "-ac", "2")


def healthy(**changes):
    """Facts of clean.mp4, with this recipe's differences replaced and marked as the defect."""
    facts = {
        "video.count": 1,
        "audio.count": 1,
        "video.0.codec_name": "h264",
        "video.0.width": 320,
        "video.0.height": 240,
        "video.0.pix_fmt": "yuv420p",
        "video.0.sample_aspect_ratio": "1:1",
        "video.0.display_aspect_ratio": "4:3",
        "video.0.field_order": "progressive",
        "video.0.r_frame_rate": "30/1",
        "video.0.avg_frame_rate": "30/1",
        "video.0.nb_read_packets": 60,
        "video.0.rotation": None,
        "audio.0.codec_name": "aac",
        "audio.0.channels": 2,
        "audio.0.sample_rate": 48000,
    }
    times = {"video.0.start_time": 0.0, "audio.0.start_time": 0.0, "format.duration": 2.0}
    changes = {k.replace("__", "."): v for k, v in changes.items()}
    unknown = set(changes) - set(facts) - set(times)
    if unknown:
        raise ValueError(f"not a healthy() fact: {sorted(unknown)}")
    out = [eq(k, changes.get(k, v), defect=k in changes) for k, v in facts.items()]
    out += [approx(k, changes.get(k, v), defect=k in changes) for k, v in times.items()]
    return tuple(out)


def without(checks, *prefixes):
    return tuple(c for c in checks if not c.fact.startswith(prefixes))


_ALL = (
    Recipe(
        "clean", "clean.mp4",
        "Healthy control: 320x240, 30 fps, H.264 + stereo AAC, 2 s",
        "None. If your code fails on this one, the problem is not the pathology.",
        (*source(), *h264(), *AAC),
        healthy(),
    ),
    Recipe(
        "vfr", "vfr.mp4",
        "Variable frame rate: 30 fps for 1 s, then 10 fps for 1 s",
        "frame_index / r_frame_rate is not the frame's time: 40 frames / 30 fps = 1.33 s, but the file runs 2 s.",
        # Keep every frame before t=1, then every third one: 30 + 10 = 40 frames.
        (*source(), "-vf", "select='if(lt(t,1),1,not(mod(n,3)))'", "-fps_mode", "vfr",
         *h264("-bf", "0"), *AAC),
        # The last frame starts at 57/30 s and is stored as lasting 1/30 s, so the video track
        # is 58/30 s long: 40 / (58/30) = 600/29.
        healthy(video__0__avg_frame_rate="600/29", video__0__nb_read_packets=40),
    ),
    Recipe(
        "rotation", "rotation.mp4",
        "Display matrix of -90 degrees, like a phone clip held upright",
        "Stored size is 320x240, but players and ffmpeg's decoder show 240x320.",
        (*source(video_input=("-noautorotate", "-display_rotation", "-90")), *h264(), *AAC),
        healthy(video__0__rotation=-90),
    ),
    Recipe(
        "odd-sar", "odd-sar.mp4",
        "Non-square pixels: sample aspect ratio 8:9",
        "width / height says 4:3, the picture is meant to be shown at 32:27.",
        (*source(), "-vf", "setsar=8/9", *h264(), *AAC),
        healthy(video__0__sample_aspect_ratio="8:9", video__0__display_aspect_ratio="32:27"),
    ),
    Recipe(
        "ten-bit", "ten-bit.mp4",
        "10-bit 4:2:0 H.264 (High 10 profile)",
        "Code that assumes one byte per sample reads garbage.",
        (*source(), *h264(pix_fmt="yuv420p10le"), *AAC),
        (*healthy(video__0__pix_fmt="yuv420p10le"), eq("video.0.profile", "High 10", True)),
    ),
    Recipe(
        "interlaced", "interlaced.mp4",
        "Interlaced, top field first: two moments in time woven into each frame",
        "avg_frame_rate says 30, but there are 60 distinct moments per second. Scaling without deinterlacing smears them.",
        (*source(rate=60), "-vf", "tinterlace=interleave_top,setfield=tff",
         *h264("-flags", "+ilme+ildct", "-x264-params", "tff=1"), *AAC),
        healthy(video__0__field_order="tt"),
    ),
    Recipe(
        "mono-audio", "mono-audio.mp4",
        "The only audio track has a single channel",
        "Taking the right channel with pan=mono|c0=c1 exits 0 and gives silence, not an error.",
        (*source(), *h264(), "-c:a", "aac", "-b:a", "96k", "-ac", "1"),
        (*healthy(audio__0__channels=1), eq("audio.0.channel_layout", "mono", True)),
    ),
    Recipe(
        "two-audio-tracks", "two-audio-tracks.mp4",
        "Two stereo AAC audio tracks, like a screen recorder",
        "ffmpeg without -map keeps only one audio track.",
        # Three lavfi inputs, one video plus two independent 2-second tones.
        (*source(), "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2",
         "-map", "0", "-map", "1", "-map", "2", *h264(), *AAC),
        (*healthy(audio__count=2), eq("audio.1.codec_name", "aac"),
         eq("audio.1.channels", 2), eq("audio.1.sample_rate", 48000),
         approx("audio.1.start_time", 0.0)),
    ),
    Recipe(
        "no-audio", "no-audio.mp4",
        "No audio track at all (not a silent one)",
        "-map 0:a and [0:a] in a filtergraph make ffmpeg fail.",
        (*source(audio=False), *h264()),
        without(healthy(audio__count=0), "audio.0."),
    ),
    Recipe(
        "negative-start", "negative-start.mkv",
        "Audio starts at -0.5 s, video at 0",
        "format.start_time is below zero, so max(0, t) or an unsigned timestamp breaks sync.",
        (*source(audio_input=("-itsoffset", "-0.5"), audio_seconds=2.5), *h264("-bf", "0"),
         "-c:a", "pcm_s16le", "-ac", "2", "-avoid_negative_ts", "disabled"),
        # Matroska reports where the file ends (2.0 s), not how long it plays (2.5 s).
        (*without(healthy(audio__0__start_time=-0.5), "audio.0.codec_name"),
         eq("audio.0.codec_name", "pcm_s16le"),
         approx("format.start_time", -0.5, defect=True)),
    ),
    Recipe(
        "bframe-delay", "bframe-delay.mp4",
        "B-frame reordering delay left visible: no edit list to hide it",
        "Video starts 2 frames (0.0667 s) after audio. Resetting each stream to zero shifts sync.",
        (*source(), *h264("-bf", "3", "-x264-params", "b-adapt=0"), *AAC, "-use_editlist", "0"),
        (*healthy(video__0__start_time=2 / 30, format__duration=2 + 2 / 30),
         eq("video.0.has_b_frames", 2)),
    ),
    Recipe(
        "concat-a", "concat-a.mp4",
        "First half of a pair that must not be stream-copied together",
        "See concat-b. On its own this file is healthy.",
        (*source(), *h264(), *AAC),
        healthy(),
    ),
    Recipe(
        "concat-b", "concat-b.mp4",
        "Second half: different size, frame rate, sample rate and channel count",
        "ffmpeg -f concat -c copy on the pair exits 0, but the video track is not 4 s long and changes size midway.",
        (*source(size="640x360", rate=25, sample_rate=44100), *h264(),
         "-c:a", "aac", "-b:a", "96k", "-ac", "1"),
        healthy(video__0__width=640, video__0__height=360, video__0__display_aspect_ratio="16:9",
                video__0__r_frame_rate="25/1", video__0__avg_frame_rate="25/1",
                video__0__nb_read_packets=50, audio__0__sample_rate=44100, audio__0__channels=1),
    ),
    Recipe(
        "truncated-tail", "truncated-tail.mp4",
        "Index at the front, last 40% of the bytes missing",
        "ffprobe exits 0 and still reports the full 2 s and 60 frames. Only counting packets shows the loss.",
        (*source(), *h264(), *AAC, "-movflags", "+faststart"),
        (*without(healthy(), "video.0.nb_read_packets"),
         eq("video.0.nb_frames", 60),
         lt("video.0.nb_read_packets", 60, True),
         lt("audio.0.nb_read_packets", 90, True)),
        keep=0.6,
    ),
    Recipe(
        "truncated-no-moov", "truncated-no-moov.mp4",
        "Index at the end, and the end is missing, like a recording that was killed",
        "ffprobe exits non-zero with 'moov atom not found'. There is nothing to read a duration from.",
        (*source(), *h264(), *AAC),
        opens=False,
        keep=0.6,
    ),
)

RECIPES = {r.name: r for r in _ALL}
