
import os
import re
import json
import time
import math
import asyncio
import argparse
import subprocess
from pathlib import Path

import requests
import edge_tts

BASE = "https://apihub.agnes-ai.com"
VIDEO_MODEL = "agnes-video-2.5-flash"
TEXT_MODEL = "agnes-2.5-flash"

API_KEY = os.environ.get("AGNES_API_KEY")

if not API_KEY:
    raise RuntimeError("AGNES_API_KEY is missing")

HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json"
}

parser = argparse.ArgumentParser()
parser.add_argument("--title", required=True)
parser.add_argument("--duration", type=int, default=40)
args = parser.parse_args()

TITLE = args.title
SCENE_COUNT = max(2, min(6, round(args.duration / 10)))
CLIP_SECONDS = max(4, min(12, round(args.duration / SCENE_COUNT)))
TOTAL_SECONDS = SCENE_COUNT * CLIP_SECONDS

OUT = Path("output")
OUT.mkdir(exist_ok=True)


def run_command(command):
    subprocess.run(command, check=True)


def generate_story():
    prompt = f"""
Create a cinematic Minecraft 3D fantasy mystery short video.

TITLE: {TITLE}

Create exactly {SCENE_COUNT} connected scenes.
Each scene must have a visual_prompt for text-to-video.

Requirements:
- Keep the same main character in every scene.
- Describe the character consistently.
- Cinematic Minecraft 3D animation.
- Fantasy mystery atmosphere.
- Strong opening hook.
- Escalating suspense.
- Unexpected twist ending.
- English narration, natural American English.
- No text, captions, logos or watermarks inside generated video.

Return ONLY valid JSON in this structure:
{{
  "character": "Detailed fixed character description",
  "narration": "Complete English voice-over narration",
  "scenes": [
    {{
      "visual_prompt": "Detailed cinematic scene prompt"
    }}
  ]
}}
"""

    response = requests.post(
        f"{BASE}/v1/chat/completions",
        headers=HEADERS,
        json={
            "model": TEXT_MODEL,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a professional cinematic short-video screenwriter."
                },
                {"role": "user", "content": prompt}
            ]
        },
        timeout=120
    )
    response.raise_for_status()

    content = response.json()["choices"][0]["message"]["content"]
    match = re.search(r"\{.*\}", content, re.S)

    if not match:
        raise RuntimeError("AI did not return valid story JSON")

    story = json.loads(match.group())

    if len(story["scenes"]) != SCENE_COUNT:
        raise RuntimeError("Incorrect number of generated scenes")

    return story


def create_video(prompt, index):
    payload = {
        "model": VIDEO_MODEL,
        "prompt": prompt,
        "mode": "text",
        "seconds": str(CLIP_SECONDS),
        "size": "720P",
        "aspect_ratio": "9:16",
        "n": 1
    }

max_retries = 5

for attempt in range(max_retries):
    response = requests.post(
        f"{BASE}/v1/videos",
        headers=HEADERS,
        json=payload,
        timeout=120
    )

    if response.status_code == 503:
        wait_time = 30 * (2 ** attempt)

        if attempt == max_retries - 1:
            response.raise_for_status()

        print(
            f"Agnes server busy. "
            f"Retrying in {wait_time} seconds..."
        )

        time.sleep(wait_time)
        continue

    response.raise_for_status()
    break

data = response.json()

    data = response.json()
    video_id = data.get("video_id")

    if not video_id:
        raise RuntimeError(f"No video_id returned: {data}")

    print(f"Scene {index}: task created: {video_id}")

    for attempt in range(90):
        time.sleep(10)

        result = requests.get(
            f"{BASE}/agnesapi",
            headers=HEADERS,
            params={
                "video_id": video_id,
                "model_name": VIDEO_MODEL
            },
            timeout=60
        )
        result.raise_for_status()
        status_data = result.json()

        status = str(status_data.get("status", "")).lower()

        print(f"Scene {index}: {status}")

        if status in ("completed", "succeeded", "success"):
            video_url = status_data.get("url")

            if not video_url:
                raise RuntimeError("Video completed but URL is missing")

            file_path = OUT / f"scene_{index}.mp4"

            download = requests.get(video_url, timeout=180)
            download.raise_for_status()
            file_path.write_bytes(download.content)

            return file_path

        if status in ("failed", "error", "cancelled"):
            raise RuntimeError(f"Video generation failed: {status_data}")

    raise TimeoutError(f"Scene {index} timed out")


async def generate_voice(text):
    voice = edge_tts.Communicate(
        text,
        voice="en-US-GuyNeural",
        rate="+0%",
        volume="+0%"
    )

    await voice.save(str(OUT / "narration.mp3"))


def get_media_duration(path):
    result = subprocess.check_output([
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path)
    ])
    return float(result.decode().strip())


def make_subtitles(text, audio_duration):
    sentences = re.split(r'(?<=[.!?])\s+', text.strip())
    sentences = [s.strip() for s in sentences if s.strip()]

    if not sentences:
        raise RuntimeError("Narration is empty")

    weights = [max(1, len(s.split())) for s in sentences]
    total_words = sum(weights)

    current = 0.0
    lines = []

    def timestamp(seconds):
        milliseconds = int(seconds * 1000)
        hours = milliseconds // 3600000
        minutes = (milliseconds % 3600000) // 60000
        seconds_part = (milliseconds % 60000) // 1000
        millis = milliseconds % 1000
        return (
            f"{hours:02}:{minutes:02}:"
            f"{seconds_part:02},{millis:03}"
        )

    for i, sentence in enumerate(sentences, start=1):
        duration = audio_duration * weights[i-1] / total_words
        start = current
        end = current + duration
        current = end

        lines.extend([
            str(i),
            f"{timestamp(start)} --> {timestamp(end)}",
            sentence,
            ""
        ])

    (OUT / "subtitles.srt").write_text(
        "\n".join(lines),
        encoding="utf-8"
    )


def assemble_video():
    clips = [OUT / f"scene_{i}.mp4" for i in range(1, SCENE_COUNT + 1)]

    concat_file = OUT / "concat.txt"

    concat_file.write_text(
        "".join(f"file '{clip.resolve()}'\n" for clip in clips),
        encoding="utf-8"
    )

    silent_video = OUT / "combined.mp4"

    run_command([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-pix_fmt", "yuv420p",
        str(silent_video)
    ])

    audio = OUT / "narration.mp3"
    audio_duration = get_media_duration(audio)

    make_subtitles(
        STORY["narration"],
        audio_duration
    )

    final_video = OUT / "final_video.mp4"

    subtitle_filter = (
        "subtitles=output/subtitles.srt:"
        "force_style='FontName=DejaVu Sans,"
        "FontSize=18,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,BorderStyle=1,"
        "Outline=2,Shadow=1,Alignment=2,MarginV=80'"
    )

    run_command([
        "ffmpeg", "-y",
        "-i", str(silent_video),
        "-i", str(audio),
        "-vf",
        "scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,setsar=1," + subtitle_filter,
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-af", "apad",
        "-t", str(TOTAL_SECONDS),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "128k",
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(final_video)
    ])

    print("FINAL VIDEO:", final_video)


print("Generating story...")
STORY = generate_story()

(OUT / "story.json").write_text(
    json.dumps(STORY, indent=2),
    encoding="utf-8"
)

print("Generating video scenes...")

for index, scene in enumerate(STORY["scenes"], start=1):
    prompt = (
        STORY["character"] + ". "
        + scene["visual_prompt"]
        + ". Minecraft 3D cinematic animation, "
        "vertical 9:16, consistent character appearance."
    )

    create_video(prompt, index)

print("Generating English narration...")
asyncio.run(generate_voice(STORY["narration"]))

print("Combining scenes, voice and subtitles...")
assemble_video()

print("PRODUCTION COMPLETE")
