
import argparse
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--title", required=True)
parser.add_argument("--duration", type=int, default=40)
args = parser.parse_args()

duration = max(5, min(args.duration, 60))
output = Path("output")
output.mkdir(exist_ok=True)

safe_title = "".join(
    c for c in args.title if c.isalnum() or c in " -_"
).strip()[:60]

target = output / "video_factory_test.mp4"

subprocess.run([
    "ffmpeg", "-y",
    "-f", "lavfi",
    "-i", "color=c=black:s=1080x1920:r=24",
    "-f", "lavfi",
    "-i", "anullsrc=r=44100:cl=stereo",
    "-t", str(duration),
    "-vf",
    "drawtext=text='VIDEO FACTORY':"
    "fontcolor=white:fontsize=64:"
    "x=(w-text_w)/2:y=(h-text_h)/2",
    "-c:v", "libx264",
    "-pix_fmt", "yuv420p",
    "-c:a", "aac",
    "-shortest",
    str(target)
], check=True)

print("Title:", safe_title)
print("Video created:", target)
