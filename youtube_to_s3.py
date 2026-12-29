#!/usr/bin/env python3
"""Put YouTube videos straight into your own S3 bucket (or R2, B2, Spaces, MinIO): the file never touches this machine.

    pip install boto3
    uvx suprsonic login                     # or export SUPRSONIC_API_KEY=omk_... 25 free credits, 8 videos: https://suprsonic.ai/get-api-key
    python youtube_to_s3.py --bucket my-bucket --region eu-west-1 https://www.youtube.com/watch?v=jNQXAC9IVRw
    python youtube_to_s3.py --bucket my-bucket --region eu-west-1 --prefix videos/ links.txt

For every link it signs one address in your bucket with your own AWS credentials and sends that address along. The video
is written there as soon as it is ready. Your credentials stay here. A link whose object is there already is skipped, so
the same command can be run again.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

API = "https://suprsonic.ai/v1/video/download"
YOUTUBE_ID = re.compile(r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([\w-]{11})")


def key() -> str:
    """The key in SUPRSONIC_API_KEY, or the one `uvx suprsonic login` keeps on this machine."""
    if given := os.environ.get("SUPRSONIC_API_KEY", "").strip():
        return given
    try:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        return (root / "suprsonic" / "key").read_text(encoding="utf-8").strip()
    except (OSError, ValueError, RuntimeError):
        return ""


def call(body: dict) -> dict:
    """One call of the API. A key takes 60 calls a minute, and a 429 says how long to wait."""
    request = urllib.request.Request(API, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": f"Bearer {key()}", "Content-Type": "application/json",
        "User-Agent": "youtube-to-s3/1.0"})
    while True:
        try:
            with urllib.request.urlopen(request, timeout=120) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as refused:
            answer = json.loads(refused.read() or b"{}")
            if refused.code != 429:
                return answer
            time.sleep((answer.get("error") or {}).get("retry_after_seconds") or 10)


def why(answer: dict) -> str:
    error = answer.get("error") or {}
    said = error.get("message") or error.get("detail") or error.get("title") or "no answer"
    return f"{said} {error['payment_url']}" if error.get("payment_url") else said


def name_of(link: str, ending: str) -> str:
    """The same name for the same link, so a second run finds what the first one saved."""
    video = YOUTUBE_ID.search(link)
    return f"{video.group(1) if video else hashlib.sha256(link.encode()).hexdigest()[:16]}.{ending}"


def storage(args: argparse.Namespace):
    # Signature version 4 at the bucket's own address: what boto3 signs by default is refused in many regions.
    endpoint = args.endpoint_url or f"https://s3.{args.region}.amazonaws.com"
    return boto3.client("s3", region_name=args.region, endpoint_url=endpoint,
                        config=Config(signature_version="s3v4", s3={"addressing_style": args.addressing}))


def is_there(s3, bucket: str, key: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except ClientError as refused:
        if refused.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return False
        raise


def main() -> int:
    parser = argparse.ArgumentParser(description="Put YouTube videos straight into your own S3 bucket.")
    parser.add_argument("links", nargs="+", help="video links, or a text file with one link a line")
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"), help="the bucket's region (R2: auto)")
    parser.add_argument("--endpoint-url", help="for R2, B2, Spaces or MinIO: the storage's own https address")
    parser.add_argument("--addressing", choices=("virtual", "path"), default="virtual", help="path for most MinIO servers")
    parser.add_argument("--prefix", default="", help="a folder in the bucket, such as videos/")
    parser.add_argument("--quality", choices=("360", "480", "720", "1080", "best"), default="1080")
    parser.add_argument("--format", choices=("mp4", "mp3", "m4a"), default="mp4")
    parser.add_argument("--webhook-url", help="an https address that is told when each file is in the bucket")
    parser.add_argument("--no-wait", action="store_true", help="hand the links over and stop")
    args = parser.parse_args()
    if not key():
        parser.error("sign in with `uvx suprsonic login`, or set SUPRSONIC_API_KEY (free at https://suprsonic.ai/get-api-key?utm_source=youtube-to-s3&utm_medium=cli)")

    links = []
    for given in args.links:
        if os.path.isfile(given):
            with open(given, encoding="utf-8") as file:
                links += [line.strip() for line in file if line.strip() and not line.startswith("#")]
        else:
            links.append(given)

    s3, running, failed = storage(args), {}, 0
    for link in dict.fromkeys(links):
        key = args.prefix + name_of(link, args.format)
        if is_there(s3, args.bucket, key):
            print(f"there already  s3://{args.bucket}/{key}")
            continue
        # The address has to outlive the download: 12 hours is enough for the longest recordings.
        put = s3.generate_presigned_url("put_object", Params={"Bucket": args.bucket, "Key": key}, ExpiresIn=12 * 3600)
        answer = call({"url": link, "quality": args.quality, "format": args.format, "upload_url": put,
                       **({"webhook_url": args.webhook_url} if args.webhook_url else {})})
        if not answer.get("success"):
            failed += 1
            print(f"no file        {link}: {why(answer)}", file=sys.stderr)
            continue
        running[answer["data"]["job_id"]] = (link, key)
        print(f"on its way     {link} (job {answer['data']['job_id']})")

    while running and not args.no_wait:
        time.sleep(5)
        for job, (link, key) in list(running.items()):
            answer = call({"job_id": job, "background": True})
            data = answer.get("data") or {}
            upload = data.get("upload") or {}
            if answer.get("success") and upload.get("state") == "delivered":
                print(f"saved          s3://{args.bucket}/{key} ({data.get('title')}, {data.get('filesize_mb')} MB)")
            elif not answer.get("success") or upload.get("state") == "gave_up":
                failed += 1
                print(f"no file        {link}: {upload.get('last_answer') or why(answer)}", file=sys.stderr)
            else:
                continue
            del running[job]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
