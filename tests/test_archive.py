"""Exercise the installed command with real request serialization and signing, without billing anyone."""
import json
import os
import subprocess
import sys
import urllib.error
from email.message import Message
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from botocore.exceptions import ClientError

import youtube_to_s3 as cli

ONE = "https://youtu.be/aaaaaaaaaaa"
TWO = "https://www.youtube.com/watch?v=bbbbbbbbbbb"
THREE = "https://www.youtube.com/shorts/ccccccccccc"
CHANNEL = "https://www.youtube.com/@example/videos"
ARGS = ["--bucket", "archive-test", "--prefix", "talks/", "--format", "m4a"]
CHECKOUT = "https://suprsonic.ai/api/subscription/pack-pay/private-test"


@pytest.fixture
def service(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("SUPRSONIC_API_KEY", "test")
    monkeypatch.setattr(cli.time, "sleep", lambda delay: None)
    state = SimpleNamespace(links=[ONE, TWO, THREE], requests=[], starts=[], checks=[], saved=set(), credits=25,
                            status="delivered", deny=False, refused=False, polls=[], signed=[])

    def exists(s3, bucket, object_name):
        state.checks.append(object_name)
        if state.deny:
            raise ClientError({"Error": {"Code": "AccessDenied"}, "ResponseMetadata": {"HTTPStatusCode": 403}}, "head_object")
        return object_name in state.saved

    def respond(request, timeout):
        target = urlsplit(request.full_url)
        assert target.hostname == "suprsonic.ai"
        assert request.get_header("User-agent").startswith("youtube-to-s3")
        body = json.loads(request.data) if request.data else {}
        state.requests.append((target.path, body))
        if target.path == "/v1/video/captions/list":
            assert not request.has_header("Authorization")
            assert body["url"] == CHANNEL
            data = {"videos": [{"url": link} for link in state.links], "cut": False}
        else:
            assert request.get_header("Authorization") == "Bearer test"
            if target.path == "/v1/account":
                assert request.get_method() == "GET"
                need = int(parse_qs(target.query)["need"][0])
                short = max(need - state.credits, 0)
                data = {"credits": state.credits, "need": {"credits": need, "enough": not short, "short": short,
                        "offer": {"id": "starter_500", "credits": 500, "price_usd": 9, "url": CHECKOUT, "covers": True}}}
            elif "url" in body:
                assert target.path == "/v1/video/download"
                state.starts.append(body)
                if state.refused:
                    error = {"error": {"status": 402, "payment_url": CHECKOUT}}
                    raise urllib.error.HTTPError(request.full_url, 402, "", Message(), BytesIO(json.dumps(error).encode()))
                put = urlsplit(body["upload_url"])
                assert put.scheme == "https"
                assert "if-none-match" in parse_qs(put.query)["X-Amz-SignedHeaders"][0].split(";")
                assert body["upload_headers"] == {"If-None-Match": "*"}
                data = {"job_id": str(len(state.starts))}
            else:
                job = int(body["job_id"])
                state.polls.append(job)
                assert body["background"]
                dest = state.starts[job-1]["upload_url"].partition("?")[0]
                data = {"status": "done", "upload": {"state": state.status, "url": dest, "last_answer": "HTTP 403"}}
                if state.status == "delivered":
                    state.saved.add(urlsplit(dest).path.lstrip("/"))
        return BytesIO(json.dumps({"success": True, "data": data}).encode())

    monkeypatch.setattr(cli, "is_there", exists)
    monkeypatch.setattr(cli.urllib.request, "build_opener", lambda _: SimpleNamespace(open=respond))
    return state


def test_installed_entry_point_without_credentials(tmp_path):
    env = {**os.environ, "XDG_CONFIG_HOME": str(tmp_path), "SUPRSONIC_API_KEY": ""}
    result = subprocess.run([sys.executable, "-m", "youtube_to_s3", *ARGS, ONE], env=env, capture_output=True, text=True)
    assert result.returncode == 2 and "get-api-key" in result.stderr and "Traceback" not in result.stderr


def test_preview_matches_the_api_catalog():
    catalog = Path(__file__).resolve().parent.parent.parent.parent / "apps/shared/data/unified-apis.json"
    if not catalog.is_file():
        pytest.skip("API catalog is in the source monorepo")
    download = next(a for a in json.loads(catalog.read_text())["apis"] if a["id"] == "video-download")
    cost = {m["value"]: m["credits"] for m in download["modes"]}
    assert cli.CREDITS == {"mp4": cost["video"], "mp3": cost["audio"], "m4a": cost["audio"]}


def test_s3_reports_absence_only_for_a_missing_object():
    def head(**kwargs):
        raise ClientError({"Error": {"Code": str(status)}, "ResponseMetadata": {"HTTPStatusCode": status}}, "head_object")

    client = SimpleNamespace(head_object=head)
    status = 404
    assert not cli.is_there(client, "archive", "new.mp4")
    status = 403
    with pytest.raises(ClientError):
        cli.is_there(client, "archive", "private.mp4")


def test_collection_sample_and_incremental_rerun(service, capsys):
    service.links += ["https://www.youtube.com/watch?v=aaaaaaaaaaa"]
    service.saved.add("talks/aaaaaaaaaaa.m4a")
    args = ARGS + ["--collection", CHANNEL, "--max-credits", "2", "--limit", "1"]
    assert cli.main(args) == 0
    assert [s["url"] for s in service.starts] == [TWO]
    assert cli.main(args) == 0
    assert [s["url"] for s in service.starts] == [TWO, THREE]
    assert cli.main(args) == 0
    assert len(service.starts) == 2 and service.polls == [1, 2]
    text = capsys.readouterr().out
    assert "Saved s3://archive-test/talks/bbbbbbbbbbb.m4a" in text
    assert "already in your bucket" in text and "X-Amz" not in text


def test_without_key_or_bucket_a_preview_only_lists(service, monkeypatch, capsys):
    monkeypatch.delenv("SUPRSONIC_API_KEY")
    service.links = [f"https://youtu.be/{n:011d}" for n in range(247)]
    assert cli.main(["--collection", CHANNEL, "--format", "m4a", "--dry-run"]) == 0
    assert "494 credits" in capsys.readouterr().out
    assert len(service.requests) == 1 and not service.checks


def test_an_audio_archive_resumes_in_a_growing_channel(service, capsys):
    service.credits = 500
    service.links = [f"https://youtu.be/{n:011d}" for n in range(247)]
    args = ARGS + ["--collection", CHANNEL, "--max-credits", "500"]
    assert cli.main(args) == 0
    assert len(service.saved) == len(service.starts) == 247
    assert "494 credits" in capsys.readouterr().out
    service.links.insert(0, THREE)
    service.credits -= 494
    assert cli.main(args) == 0
    assert len(service.starts) == 248 and service.starts[-1]["url"] == THREE
    assert "At most 2 credits" in capsys.readouterr().out


def test_refill_in_ci_has_no_private_link_and_rerun_after_checkout_saves_only_new(service, monkeypatch, capsys):
    service.credits = 1
    service.saved.add("talks/aaaaaaaaaaa.m4a")
    monkeypatch.setenv("CI", "true")
    args = ARGS + [ONE, TWO, THREE]
    assert cli.main(args) == 1 and not service.starts
    out = capsys.readouterr().out
    assert "3 more credits" in out and "buy_pack=starter_500" in out and CHECKOUT not in out
    service.credits += 500
    assert cli.main(args) == 0
    assert [s["url"] for s in service.starts] == [TWO, THREE]


def test_owner_receives_the_account_offer_and_the_smaller_sample(service, monkeypatch, capsys):
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    service.credits = 3
    assert cli.main(ARGS + [ONE, TWO, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert CHECKOUT in out and "--limit 1" in out and "500 credits for $9" in out and not service.starts


def test_limits_are_checked_before_start(service):
    with pytest.raises(SystemExit):
        cli.main(ARGS + ["--collection", CHANNEL])
    assert cli.main(ARGS + [ONE, TWO, "--max-credits", "3"]) == 1
    assert not service.requests


def test_write_denied_stops_before_rest_of_list(service):
    service.status = "gave_up"
    assert cli.main(ARGS + [ONE, TWO, THREE]) == 1
    assert len(service.starts) == 1 and not service.saved


def test_billing_refusal_after_quote_stops_dispatch(service, capsys):
    service.refused = True
    assert cli.main(ARGS + [ONE, TWO]) == 1
    assert len(service.starts) == 1 and CHECKOUT not in capsys.readouterr().err


def test_unreadable_bucket_never_submits(service):
    service.deny = True
    assert cli.main(ARGS + [ONE]) == 1 and not service.requests


def test_text_list_and_r2_preserve_destination_and_webhook(service, tmp_path):
    links = tmp_path / "talks.txt"
    links.write_text(f"# selected\n{ONE}\n{ONE}\n{TWO}\n")
    args = ARGS + ["--region", "auto", "--endpoint-url", "https://account.r2.cloudflarestorage.com",
                   "--no-wait", "--webhook-url", "https://example.org/hook", str(links)]
    assert cli.main(args) == 0 and not service.polls
    assert len(service.starts) == 2
    for sent in service.starts:
        assert urlsplit(sent["upload_url"]).hostname == "archive-test.account.r2.cloudflarestorage.com"
        assert sent["webhook_url"] == "https://example.org/hook"


def test_repeated_video_and_distinct_sources_do_not_overwrite_one_another():
    assert cli.name_of(ONE, "mp4") == cli.name_of("https://youtube.com/shorts/aaaaaaaaaaa", "mp4") == "aaaaaaaaaaa.mp4"
    assert cli.name_of("https://example.com/watch?v=aaaaaaaaaaa", "mp4") != cli.name_of(ONE, "mp4")
