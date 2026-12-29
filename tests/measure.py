"""Four ways to bring a YouTube video into an S3 bucket, tried from this machine on the same eight public videos.
Run by hand on cloud servers (.github/workflows/measure.yml), with an S3 of its own (moto) beside it as the bucket. Without a Suprsonic
key the last way is left out."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import boto3
import yt_dlp
from botocore.config import Config

VIDEOS = (os.environ.get("VIDEOS") or "jNQXAC9IVRw aqz-KE-bpKQ dQw4w9WgXcQ k5Z7sFwFF7Q UF8uR6Z6KLc arj7oStGLkU YE7VzlLtp-4 LXb3EKWsInQ").split()
WAYS = (os.environ.get("WAYS") or "file single merged hosted").split()
BUCKET, PREFIX = os.environ["BUCKET"], os.environ.get("PREFIX", "")
API, KEY = "https://suprsonic.ai/v1/video/download", os.environ.get("SUPRSONIC_API_KEY", "")
s3 = boto3.client("s3", endpoint_url=os.environ["ENDPOINT"], region_name=os.environ.get("REGION", "us-east-1"),
                  config=Config(signature_version="s3v4", s3={"addressing_style": os.environ.get("STYLE", "path")}))


def disk(folder, seen, stop):
    """The most this folder held at any moment."""
    while not stop.wait(0.2):
        size = 0
        for f in Path(folder).rglob("*"):
            try:
                size += f.stat().st_size
            except OSError:
                pass
        seen[0] = max(seen[0], size)


def file(link, name):
    """The usual way: yt-dlp writes the file, boto3 sends it."""
    with tempfile.TemporaryDirectory() as folder:
        seen, stop = [0], threading.Event()
        threading.Thread(target=disk, args=(folder, seen, stop), daemon=True).start()
        wants = {"format": "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]", "merge_output_format": "mp4",
                 "outtmpl": f"{folder}/v.%(ext)s", "quiet": True, "no_warnings": True, "noprogress": True}
        try:
            with yt_dlp.YoutubeDL(wants) as ydl:
                ydl.download([link])
            s3.upload_file(f"{folder}/v.mp4", BUCKET, name + ".mp4", ExtraArgs={"ContentType": "video/mp4"})
        finally:
            stop.set()
    return name + ".mp4", seen[0]


def pipe(wanted, ending):
    """No file on this machine: yt-dlp writes to its output, boto3 reads it from there and sends it in parts."""

    def way(link, name):
        with tempfile.TemporaryDirectory() as folder:
            seen, stop = [0], threading.Event()
            threading.Thread(target=disk, args=(folder, seen, stop), daemon=True).start()
            run = subprocess.Popen([sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "-f", wanted, "-o", "-", link], cwd=folder,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            words = []
            threading.Thread(target=lambda: words.append(run.stderr.read()), daemon=True).start()
            s3.upload_fileobj(run.stdout, BUCKET, name + ending)
            stop.set()
            if run.wait():
                s3.delete_object(Bucket=BUCKET, Key=name + ending)  # a broken pipe leaves half a file, or an empty one
                time.sleep(0.2)
                raise RuntimeError(b"".join(words).decode("utf-8", "replace").strip().splitlines()[-1])
        return name + ending, seen[0]

    return way


def hosted(link, name):
    """Suprsonic fetches it and puts it at the address we signed. On a machine without a public bucket: its file's link."""
    import httpx

    body = {"url": link, "quality": "720"}
    public = os.environ["ENDPOINT"].startswith("https://")
    if public:
        body["upload_url"] = s3.generate_presigned_url("put_object", Params={"Bucket": BUCKET, "Key": name + ".mp4"}, ExpiresIn=3600)
    until = time.monotonic() + 900
    while time.monotonic() < until:
        said = httpx.post(API, json=body, headers={"Authorization": f"Bearer {KEY}"}, timeout=120).json()
        if not said.get("success"):
            raise RuntimeError(f"{said['error'].get('title')}: {said['error'].get('detail')}")
        data = said["data"]
        body = {"job_id": data.get("job_id")}
        state = (data.get("upload") or {}).get("state")
        if public and state == "delivered" or not public and (data.get("download_url") or data.get("url")) and data.get("status") in (None, "done", "ready"):
            return (name + ".mp4", 0) if public else (None, 0)
        if state == "gave_up":
            raise RuntimeError(str(data["upload"].get("last_answer")))
        time.sleep(3)
    raise TimeoutError("no file in 15 minutes")


ALL = {"file": ("yt-dlp to a file, then upload_file", file),
       "single": ("yt-dlp -o - into upload_fileobj, one ready file", pipe("b", ".mp4")),
       "merged": ("yt-dlp -o - into upload_fileobj, picture and sound", pipe("bv*[height<=720]+ba", ".mkv")),
       "hosted": ("Suprsonic, upload_url", hosted)}


def probe(key):
    """What is in the bucket now: its size, what a player reads in it, and whether it can jump in it."""
    size = s3.head_object(Bucket=BUCKET, Key=key)["ContentLength"]
    url = s3.generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=600)
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name,height:format=duration,format_name",
                          "-of", "json", url], capture_output=True, text=True, timeout=120)
    got = json.loads(out.stdout or "{}")
    return {"mb": round(size / 1e6, 1), "height": max([s.get("height", 0) for s in got.get("streams", [])] or [0]),
            "codecs": [s["codec_name"] for s in got.get("streams", [])], "container": got.get("format", {}).get("format_name"),
            "seconds_long": got.get("format", {}).get("duration")}


rows = []
for way in WAYS:
    words, do = ALL[way]
    if way == "hosted" and not KEY:
        continue
    arrived = 0
    for n, video in enumerate(VIDEOS):
        began = time.monotonic()
        try:
            key, held = do(f"https://www.youtube.com/watch?v={video}", f"{PREFIX}{way}-{n}")
            took = round(time.monotonic() - began, 1)
            said = {"took": took, "disk_mb": round(held / 1e6, 1), **(probe(key) if key else {})}
            arrived += 1
            if key:
                s3.delete_object(Bucket=BUCKET, Key=key)
        except Exception as error:
            said = {"error": f"{type(error).__name__}: {' '.join(str(error).split())[:200]}", "took": round(time.monotonic() - began, 1)}
        print(way, video, json.dumps(said), flush=True)
    rows.append(f"| {words} | {arrived} of {len(VIDEOS)} |")
print("\n".join(rows))
if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
    Path(summary).write_text(f"yt-dlp {yt_dlp.version.__version__}\n\n| Way | Arrived |\n|---|---|\n" + "\n".join(rows) + "\n")
