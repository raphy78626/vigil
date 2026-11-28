"""Turn frames recorded by vigil_demo_harness.py into an MP4.

    python3 backend/scripts/assemble_demo.py <frames-dir> <out.mp4>

Each frame lasts until the next one was captured (real time), except frames
flagged "ff" (waiting on a replay), which are squeezed so the whole wait
plays in FF_TARGET_SECONDS.
"""

import json
import subprocess
import sys
from pathlib import Path

FF_TARGET_SECONDS = 12.0  # the whole fast-forwarded wait plays in this long
MAX_FRAME = 1.0  # cap any single frame (e.g. a slow network wait)

src, out = Path(sys.argv[1]), Path(sys.argv[2])
frames = json.loads((src / "frames.json").read_text())
def raw(i):
    nxt = frames[i + 1]["t"] if i + 1 < len(frames) else frames[i]["t"] + 1.5
    return min(max(nxt - frames[i]["t"], 0.02), MAX_FRAME)

ff_total = sum(raw(i) for i, f in enumerate(frames) if f["ff"])
ff_scale = min(1.0, FF_TARGET_SECONDS / ff_total) if ff_total else 1.0
lines = []
for i, f in enumerate(frames):
    d = raw(i) * (ff_scale if f["ff"] else 1.0)
    lines.append(f"file '{(src / f['file']).resolve()}'\nduration {d:.3f}")
lines.append(f"file '{(src / frames[-1]['file']).resolve()}'")  # concat demuxer needs the last file twice
(src / "concat.txt").write_text("\n".join(lines) + "\n")
out.parent.mkdir(parents=True, exist_ok=True)
subprocess.run([
    "ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(src / "concat.txt"),
    "-vf", "fps=30,scale=1440:900:flags=lanczos,format=yuv420p",
    "-c:v", "libx264", "-crf", "20", "-preset", "slow", "-movflags", "+faststart", str(out),
], check=True)
print(out)
