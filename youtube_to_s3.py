"""Archive public recordings directly to object storage. Only links and receipts pass through this machine."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

SITE = "https://suprsonic.ai"
SOURCE = "youtube-to-s3"
TAGS = {"utm_source": SOURCE, "utm_medium": "cli"}
KEY_PAGE = f"{SITE}/get-api-key?{urlencode(TAGS)}"
PLANS = f"{SITE}/plans?{urlencode(TAGS)}"
# The published video-download modes. Checked against unified-apis.json in the source repository.
CREDITS = {"mp4": 3, "mp3": 2, "m4a": 2}
try:
    AGENT = f"{SOURCE}/{version(SOURCE)}"
except PackageNotFoundError:
    AGENT = SOURCE


def api_key() -> str:
    """The key in SUPRSONIC_API_KEY, or the one 'uvx suprsonic login' keeps on this machine."""
    if given := os.environ.get("SUPRSONIC_API_KEY", "").strip():
        return given
    try:
        root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        return (root / "suprsonic" / "key").read_text(encoding="utf-8").strip()
    except (OSError, ValueError, RuntimeError):
        return ""


def call(route: str, token: str = "", body: dict | None = None) -> dict:
    """Only Suprsonic receives the API key. A listing is public, and a balance check is free."""
    headers = {"User-Agent": AGENT, "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"{SITE}/v1/{route}", json.dumps(body).encode() if body else None, headers)
    # A redirect must not forward the key or a presigned upload to a different host.
    opener = urllib.request.build_opener(NoRedirects)
    while True:
        try:
            with opener.open(request, timeout=120) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as refused:
            with refused:
                try:
                    payload = json.load(refused)
                    error = payload.get("error") or {"code": payload.get("code")}
                except (ValueError, AttributeError):
                    error = {}
            if not isinstance(error, dict):
                error = {}
            delay = error.get("retry_after_seconds")
            if refused.code == 429 and isinstance(delay, (int, float)) and delay > 0:
                time.sleep(delay)
                continue
            return {"success": False, "status": refused.code, "error": error}


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def why(answer: dict) -> str:
    error = answer.get("error") or {}
    if answer.get("status") == 402 or error.get("payment_url"):
        return f"Check credits and billing, then rerun the command. {PLANS}"
    if answer.get("status") == 401:
        return f"Sign in again or set SUPRSONIC_API_KEY. {KEY_PAGE}"
    # A validation response can include request inputs. Do not copy signed URLs to a log.
    return str(answer.get("code") or error.get("code") or error.get("title") or f"Request failed (HTTP {answer.get('status', 'unknown')})")


def name_of(link: str, ending: str) -> str:
    """Keep the original video ID names. Do not treat another site's v parameter as a YouTube ID."""
    url = urlsplit(link)
    if url.scheme not in ("https", "http") or not url.hostname or url.username is not None:
        raise ValueError("Expected HTTP(S) video links without credentials.")
    path = url.path.strip("/").split("/")
    video = ""
    if url.hostname == "youtu.be":
        video = path[0]
    elif url.hostname in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        if path == ["watch"]:
            video = parse_qs(url.query).get("v", [""])[0]
        elif len(path) == 2 and path[0] in ("shorts", "live", "embed"):
            video = path[1]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
        video = hashlib.sha256(link.encode()).hexdigest()[:16]
    return f"{video}.{ending}"


def storage(args: argparse.Namespace):
    endpoint = args.endpoint_url or f"https://s3.{args.region}.amazonaws.com"
    if urlsplit(endpoint).scheme != "https":
        raise ValueError("Use a public HTTPS storage endpoint.")
    return boto3.client("s3", region_name=args.region, endpoint_url=endpoint,
                        config=Config(signature_version="s3v4", s3={"addressing_style": args.addressing}))


def is_there(s3, bucket: str, object_name: str) -> bool:
    try:
        s3.head_object(Bucket=bucket, Key=object_name)
        return True
    except ClientError as refused:
        if refused.response["ResponseMetadata"]["HTTPStatusCode"] == 404:
            return False
        raise


def collection(url: str, older: bool = False) -> dict:
    ask = {"url": url, "older": older}
    result = call("video/captions/list", body=ask)
    if not result.get("success"):
        raise ValueError(f"Could not list this channel or playlist. {why(result)}")
    return result["data"]


def sources(args: argparse.Namespace) -> dict[str, str]:
    """One start per object, preserving source order. No untrusted playlist entry is read as a local path."""
    links: list[str] = []
    for given in args.links:
        if os.path.isfile(given):
            with open(given, encoding="utf-8-sig") as file:
                links.extend(line.strip() for line in file if line.strip() and not line.lstrip().startswith("#"))
        else:
            links.append(given)
    if args.collection:
        listed = collection(args.collection, older=bool(args.bucket) or not args.limit)
        if listed.get("cut") and not args.bucket and args.limit and args.limit > len(listed["videos"]):
            listed = collection(args.collection, older=True)
        links.extend(video["url"] for video in listed["videos"])
        if listed.get("cut") and (not args.limit or args.bucket or args.limit > len(listed["videos"])):
            print(f"The listing stops at {listed['most']:,} entries. There may be older videos.")
    targets: dict[str, str] = {}
    for link in links:
        targets.setdefault(args.prefix + name_of(link, args.format), link)
    if not targets:
        raise ValueError("No video links found.")
    return targets


def quote(token: str, count: int, price: int) -> bool:
    """A signed checkout belongs in the owner's terminal only. CI logs link to ordinary sign-in."""
    cost = count * price
    print(f"{count:,} new files at {price} credits each. At most {cost:,} credits for this run.")
    if not token:
        print(f"Sign in with 'uvx suprsonic login' or set SUPRSONIC_API_KEY. {KEY_PAGE}")
        print(f"To see pack prices, visit {PLANS}")
        return False
    result = call(f"account?need={cost}", token)
    if not result.get("success"):
        raise ValueError(why(result))
    account = result["data"]
    need = account["need"]
    left = int(account["credits"])
    print(f"Your account has {left:,} credits.")
    if need["enough"]:
        return True
    offer = need.get("offer")
    print(f"Up to {int(need['short']):,} more credits needed if all are new.")
    if offer and offer["covers"]:
        page = f"{SITE}/get-api-key?" + urlencode({**TAGS, "buy_pack": offer["id"], "sent_by": "account_need"})
        if sys.stdout.isatty() and not os.getenv("CI"):
            page = offer["url"]
        print(f"Add {offer['credits']:,} credits for ${offer['price_usd']} once and rerun. {page}")
    else:
        print(f"Review your account and add credits before continuing. {PLANS}")
    if left >= price:
        print(f"To start smaller, rerun with --limit {left // price}.")
    return False


def stop_on_error(answer: dict) -> bool:
    error = answer.get("error") or {}
    return (answer.get("status") or error.get("status")) in (401, 402, 403, 429) or bool(error.get("payment_url"))


def archive(args: argparse.Namespace, s3: Any, token: str, missing: dict[str, str]) -> int:
    """Retain the job ID and exact destination for each accepted upload. Stop dispatching on a billing refusal."""
    pending: dict[str, tuple[str, str]] = {}
    failed = False
    # Confirm the first write before submitting the rest. A bucket that allows reads can still reject writes.
    # After that use the API's upload concurrency, so a failed destination never takes the whole list with it.
    todo = iter(missing.items())
    accepting = True
    confirmed = False

    def submit(name: str, link: str) -> bool:
        nonlocal failed
        # A second check at write time protects against another run finishing after our HEAD.
        put = s3.generate_presigned_url("put_object", Params={"Bucket": args.bucket, "Key": name, "IfNoneMatch": "*"},
                                        ExpiresIn=12 * 3600)
        answer = call("video/download", token, {
            "url": link, "quality": args.quality, "format": args.format, "upload_url": put,
            "upload_headers": {"If-None-Match": "*"},
            **({"webhook_url": args.webhook_url} if args.webhook_url else {}),
        })
        if not answer.get("success"):
            failed = True
            print(f"No file for {name}. {why(answer)}", file=sys.stderr)
            return not stop_on_error(answer)
        job = answer["data"]["job_id"]
        if job in pending:
            raise ValueError(f"Job {job} matched two destinations. Check your bucket before rerunning.")
        pending[job] = (name, put.partition("?")[0])
        print(f"Submitted {name} (job {job})", flush=True)
        return True

    while accepting or pending:
        while accepting and (args.no_wait or len(pending) < (3 if confirmed else 1)):
            pair = next(todo, None)
            accepting = pair is not None and submit(*pair)
        if args.no_wait or not pending:
            break
        time.sleep(5)
        for job, (name, destination) in list(pending.items()):
            answer = call("video/download", token, {"job_id": job, "background": True})
            data = answer.get("data") or {}
            upload = data.get("upload") or {}
            if not answer.get("success"):
                print(f"No file confirmed for {name} (job {job}). {why(answer)}", file=sys.stderr)
                if stop_on_error(answer):
                    accepting = False
                failed = True
            elif upload and upload.get("url") != destination:
                print(f"Another destination is reported for job {job}. Check {name} in your bucket.", file=sys.stderr)
                failed, accepting = True, False
            elif upload.get("state") == "delivered":
                confirmed = True
                print(f"Saved s3://{args.bucket}/{name}", flush=True)
            elif upload.get("state") == "gave_up":
                failed, accepting = True, False
                print(f"Storage did not receive {name} (job {job}). {upload.get('last_answer')}", file=sys.stderr)
            elif not upload and data.get("status") == "done":
                print(f"Upload unconfirmed for {name} (job {job}). Check your bucket.", file=sys.stderr)
                failed, accepting = True, False
            else:
                continue
            del pending[job]
    return int(failed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Archive videos or audio directly in S3, R2 or compatible storage.")
    parser.add_argument("links", nargs="*", help="video links, or a text file with one link a line")
    parser.add_argument("--collection", help="a public YouTube playlist or channel URL")
    parser.add_argument("--dry-run", action="store_true", help="quote the import without starting downloads or uploads")
    parser.add_argument("--limit", type=int, help="first N missing files in source order")
    parser.add_argument("--max-credits", type=int, help="start only if the selected files fit this per-run budget")
    parser.add_argument("--bucket", help="required except for a preview without storage access")
    parser.add_argument("--region", default=os.environ.get("AWS_REGION", "us-east-1"), help="the bucket's region (R2: auto)")
    parser.add_argument("--endpoint-url", help="the HTTPS endpoint for R2, B2, Spaces or MinIO")
    parser.add_argument("--addressing", choices=("virtual", "path"), default="virtual", help="path for most MinIO servers")
    parser.add_argument("--prefix", default="", help="a folder in the bucket, such as videos/")
    parser.add_argument("--quality", choices=("360", "480", "720", "1080", "best"), default="1080")
    parser.add_argument("--format", choices=tuple(CREDITS), default="mp4")
    parser.add_argument("--webhook-url", help="an HTTPS address told when each upload ends")
    parser.add_argument("--no-wait", action="store_true", help="submit the uploads without confirming delivery")
    args = parser.parse_args(argv)
    if not args.links and not args.collection:
        parser.error("Provide a link, a file or --collection URL.")
    if args.bucket is not None and not args.bucket.strip():
        parser.error("Supply a non-empty bucket name.")
    if not args.dry_run and not args.bucket:
        parser.error("Supply --bucket or preview with --dry-run.")
    if args.collection and not args.dry_run and args.max_credits is None:
        parser.error("Use --dry-run first or set --max-credits to approve a budget for this collection.")
    if (args.limit is not None and args.limit < 1) or (args.max_credits is not None and args.max_credits < 0):
        parser.error("--limit must be positive and --max-credits cannot be negative.")
    token = api_key()
    if not token and not args.dry_run:
        parser.error(f"Sign in with 'uvx suprsonic login' or set SUPRSONIC_API_KEY. {KEY_PAGE}")
    try:
        targets = sources(args)
        s3 = storage(args) if args.bucket else None
        missing: dict[str, str] = {}
        for name, link in targets.items():
            if args.bucket is None or not is_there(s3, args.bucket, name):
                missing[name] = link
                if len(missing) == args.limit:
                    break
        if not missing:
            print("All requested files are already in your bucket.")
            return 0
        price = CREDITS[args.format]
        if args.max_credits is not None and len(missing) * price > args.max_credits:
            print(f"Nothing submitted. {len(missing):,} files need up to {len(missing) * price:,} credits. "
                  "Use --limit for fewer files or review your budget.", file=sys.stderr)
            return 1
        enough = quote(token, len(missing), price)
        if args.dry_run:
            return 0
        if not enough:
            print("Nothing submitted.", file=sys.stderr)
            return 1
        return archive(args, s3, token, missing)
    except ClientError as exc:
        print(f"Storage refused the request ({exc.response['Error']['Code']}). Check bucket and permissions.", file=sys.stderr)
    except (OSError, BotoCoreError) as exc:
        print(f"Request interrupted ({type(exc).__name__}). Check storage, credentials and submitted jobs.", file=sys.stderr)
    except (KeyError, TypeError, json.JSONDecodeError):
        print("Unexpected API response. Check submitted jobs before rerunning.", file=sys.stderr)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
