#!/usr/bin/env python3
"""Generate pixel-exact frame-0 WebP posters from every MBTI question MP4.

Single Source of Truth rule:
  Never edit *-poster.webp by hand. Update the .mp4, then run:
    python3 scripts/build-mbti-posters.py
"""
import os
import subprocess
import tempfile
from PIL import Image

ASSETS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "mbti")

# (video_filename, poster_filename)
PAIRS = [
    ("q1-umbrella-512.mp4",    "q1-umbrella-poster.webp"),
    ("q6-party-512.mp4",       "q6-party-poster.webp"),
    ("q5-door-512.mp4",        "q5-door-poster.webp"),
    ("q2-sofa-512.mp4",        "q2-sofa-poster.webp"),
    ("q3-passbook-v2-512.mp4", "q3-passbook-poster.webp"),
    ("q4-piggy-512.mp4",       "q4-piggy-poster.webp"),
    ("q7-night-512.mp4",       "q7-night-poster.webp"),
    ("q8-cafe-512.mp4",        "q8-cafe-poster.webp"),
    ("q9-suitcase-512.mp4",    "q9-suitcase-poster.webp"),
    ("q10-scale-512.mp4",      "q10-scale-poster.webp"),
    ("q11-stairs-512.mp4",     "q11-stairs-poster.webp"),
    ("q12-must-512.mp4",       "q12-must-poster.webp"),
]


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        for vid_name, poster_name in PAIRS:
            vid_path = os.path.join(ASSETS_DIR, vid_name)
            poster_path = os.path.join(ASSETS_DIR, poster_name)
            if not os.path.exists(vid_path):
                print(f"SKIP missing: {vid_path}")
                continue
            frame_png = os.path.join(tmp, poster_name + ".png")
            subprocess.run(
                ["ffmpeg", "-y", "-i", vid_path, "-frames:v", "1", frame_png],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            im = Image.open(frame_png).convert("RGB")
            im.save(poster_path, "WEBP", quality=86, method=6)
            kb = os.path.getsize(poster_path) / 1024
            print(f"OK {poster_name:26s} <- {vid_name:24s} ({im.size[0]}x{im.size[1]}, {kb:.1f}KB)")


if __name__ == "__main__":
    main()
