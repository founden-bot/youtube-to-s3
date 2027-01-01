# Archive a YouTube playlist or channel to S3 or R2


> **1-Click Editor MCP & Auto-Top-Up:** Use the same pay-on-success balance inside [Cursor](https://suprsonic.ai/mcp?client=cursor) or [VS Code](https://suprsonic.ai/mcp?client=vscode) (`https://suprsonic.ai/v1/mcp/connect`), and enable optional single-checkout Auto-Top-Up on [suprsonic.ai/plans](https://suprsonic.ai/plans) so automated video jobs never stop at HTTP 402.

Keep conference videos as MP4 or save podcast episodes as M4A or MP3. Suprsonic sends each file directly to your bucket.
Run the command again when you publish another episode. It checks the bucket and skips files that are already there.

## Preview a collection

Use a public playlist or channel you have permission to archive. This preview needs no key or bucket and spends no credits.

```bash
pip install --upgrade youtube-to-s3
youtube-to-s3 --collection 'https://www.youtube.com/@NASAJPL/videos' --format m4a --limit 10 --dry-run
```

Ten audio files need at most 20 credits. [Get a Suprsonic key](https://suprsonic.ai/get-api-key?utm_source=youtube-to-s3&utm_medium=readme)
and confirm your email for 25 free credits. A video costs 3 credits, audio alone costs 2. For example, 250 new audio files
use 500 credits. [500 credits cost $9 once](https://suprsonic.ai/get-api-key?buy_pack=starter_500&utm_source=youtube-to-s3&utm_medium=readme).
New packs last 12 months. Your storage provider bills separately.

## Save only missing recordings

Sign in with `uvx suprsonic login` or set `SUPRSONIC_API_KEY`. Use the AWS credentials for your destination.
Set `PLAYLIST_URL` to your own playlist or channel and replace the example bucket and region.

```bash
youtube-to-s3 --collection "$PLAYLIST_URL" --bucket my-bucket --region eu-west-1 \
  --prefix talks/ --format m4a --dry-run

youtube-to-s3 --collection "$PLAYLIST_URL" --bucket my-bucket --region eu-west-1 \
  --prefix talks/ --format m4a --limit 10 --max-credits 20
```

With a bucket, the preview checks existing files. With a key, it also compares the estimate to your available credits.
The second command saves up to ten missing files as `talks/VIDEO_ID.m4a`. For up to 250, use `--limit 250 --max-credits 500`.
The listing reports when older videos may be missing. You can also supply individual video URLs or a file with one URL per line.

- A collection needs an explicit credit budget. If the selection exceeds it, nothing starts. Reduce `--limit` to try fewer.
- If the account is short, the command shows the shortfall and a checkout option where available. It cannot buy credits.
  Review the purchase in your browser and run the same command again. Keep personal checkout links private.
- A download that produces no file costs nothing. A completed download costs credits even if storage later rejects the write.
  The command waits for the first successful upload before sending several at a time. If storage refuses a file, check the job ID
  and bucket permissions. You can still retrieve a completed file by job ID while available.

For Cloudflare R2, replace the region with `--region auto --endpoint-url https://ACCOUNT_ID.r2.cloudflarestorage.com`.
Use the S3-compatible keys for that bucket. A conditional write (`If-None-Match: *`) protects existing objects. Use
a separate prefix if you want a different quality of an existing MP4.

## GitHub Actions

This manual workflow previews a playlist on a Linux runner. Save it as `.github/workflows/archive.yml`, add your public
playlist URL as the repository variable `PLAYLIST_URL`, and run it from Actions. No credentials are needed to preview.

```yaml
name: Archive recordings
on: workflow_dispatch
permissions: {}
jobs:
  archive:
    runs-on: ubuntu-latest
    steps:
      - uses: founden-bot/youtube-to-s3@v0.2.0
        with:
          collection: ${{ vars.PLAYLIST_URL }}
          format: m4a
          limit: 10
```

To save the recordings, replace the step above with the one below. Set the three repository secrets and use your
bucket and region. Keep these settings in a trusted workflow. Use a private repository if the file names are private.

```yaml
      - uses: founden-bot/youtube-to-s3@v0.2.0
        env:
          SUPRSONIC_API_KEY: ${{ secrets.SUPRSONIC_API_KEY }}
          AWS_ACCESS_KEY_ID: ${{ secrets.AWS_ACCESS_KEY_ID }}
          AWS_SECRET_ACCESS_KEY: ${{ secrets.AWS_SECRET_ACCESS_KEY }}
        with:
          collection: ${{ vars.PLAYLIST_URL }}
          bucket: my-bucket
          region: eu-west-1
          prefix: talks/
          format: m4a
          limit: 10
          max-credits: 20
          preview: "false"
```

## Docker

```bash
docker run --rm -e SUPRSONIC_API_KEY -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
  suprsonicai/youtube-to-s3 --collection "$PLAYLIST_URL" --bucket my-bucket --region eu-west-1 \
  --prefix videos/ --format mp4 --limit 5 --max-credits 15
```

## Your AWS keys stay with you

The command signs an address for one object with your own credentials (a presigned PUT), and sends only that address. The service
can write that one file and nothing else, and forgets the address when the upload has ended. The credentials boto3 finds on your
machine need `s3:PutObject` on the bucket, and `s3:GetObject` and `s3:ListBucket` to see what is there already. An address signed
with temporary keys (a Lambda's role, an SSO login) stops working when those keys do, so for hours-long recordings sign with keys
that last.

## Without the command

Sign an address in your bucket and send it as `upload_url`:

```bash
PUT_URL=$(python - <<'PY'
import boto3
from botocore.config import Config
s3 = boto3.client("s3", region_name="eu-west-1", endpoint_url="https://s3.eu-west-1.amazonaws.com",
                  config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))
print(s3.generate_presigned_url("put_object", Params={"Bucket": "my-bucket", "Key": "video.mp4"}, ExpiresIn=43200))
PY
)

curl https://suprsonic.ai/v1/video/download \
  -H "Authorization: Bearer $SUPRSONIC_API_KEY" -H "Content-Type: application/json" \
  -d "{\"url\": \"https://www.youtube.com/watch?v=jNQXAC9IVRw\", \"quality\": \"1080\", \"upload_url\": \"$PUT_URL\"}"
```

In Node.js, with `npm install suprsonic @aws-sdk/client-s3 @aws-sdk/s3-request-presigner`:

```js
import { PutObjectCommand, S3Client } from "@aws-sdk/client-s3";
import { getSignedUrl } from "@aws-sdk/s3-request-presigner";
import { Suprsonic } from "suprsonic";

const s3 = new S3Client({ region: "eu-west-1" });
const put = await getSignedUrl(s3, new PutObjectCommand({ Bucket: "my-bucket", Key: "videos/zoo.mp4" }), { expiresIn: 43200 });

const { data, error } = await new Suprsonic().videoDownload("https://www.youtube.com/watch?v=jNQXAC9IVRw", {
  quality: "1080",
  upload_url: put,
  wait: true, // until it is in the bucket, or gave_up with last_answer
});
console.log(data?.upload ?? error);
```

Without an SDK, the answer comes at once with a `job_id`. Send `{"job_id": "...", "background": true}` to read how it stands:

| `data.upload.state` | |
|---|---|
| `waiting` | The video is still being fetched or written. |
| `delivered` | It is in your bucket. |
| `gave_up` | Your storage refused it. `last_answer` says why, such as `HTTP 403 (SignatureDoesNotMatch)`. Check the job ID for the temporary download link. |

Send `webhook_url` in the same call for a signed notice of the outcome.

## Other storage

| Storage | What to change |
|---|---|
| Cloudflare R2 | `--endpoint-url https://<account id>.r2.cloudflarestorage.com --region auto` |
| Backblaze B2, DigitalOcean Spaces | `--endpoint-url` with the address your bucket page shows |
| MinIO | Its public https address as `--endpoint-url`, and `--addressing path` |
| Google Cloud Storage | A version 4 signed URL with method PUT as `upload_url` |
| Azure Blob Storage | A SAS link that may write as `upload_url`, with `"upload_headers": {"x-ms-blob-type": "BlockBlob"}` |

## Options

| | |
|---|---|
| `--quality` | `360`, `480`, `720`, `1080` (default) or `best`. You get the best the video has up to that. |
| `--format` | `mp4` (default), `mp3` or `m4a`. |
| `--webhook-url` | An https address that is told when each file is in the bucket. |
| `--no-wait` | Submit without confirming writes. This skips the first-write check and can spend the entire approved budget even if storage refuses the uploads. |

The API also takes `start_seconds` and `end_seconds` for one part of a video, and links of TikTok, Instagram, Facebook, X, Vimeo and
1,000+ other sites. Recordings of up to 12 hours and files of up to 2 GB work.

Everything it does: [YouTube to S3 API](https://suprsonic.ai/compare/youtube-to-s3-api?utm_source=youtube-to-s3&utm_medium=readme).
What piping yt-dlp into S3 yourself gives, measured at home and on cloud servers: [four ways tested](https://suprsonic.ai/articles/save-youtube-video-to-s3-python?utm_source=youtube-to-s3&utm_medium=readme)
([`tests/measure.py`](https://github.com/founden-bot/youtube-to-s3/blob/main/tests/measure.py)).
To run yt-dlp in your own AWS account instead, see [yt-dlp-aws-lambda](https://github.com/founden-bot/yt-dlp-aws-lambda). For
examples in eight languages, see [youtube-video-download-api](https://github.com/founden-bot/youtube-video-download-api).

Download what you have the right to keep. Private, members-only and removed videos give no file and cost nothing.

MIT licence. Made by [Suprsonic](https://suprsonic.ai/?utm_source=youtube-to-s3&utm_medium=readme).

## Node.js / TypeScript (`npm install youtube-to-s3`)

Zero-dependency Node.js 18+ client and CLI for AWS Lambda, Vercel, Cloudflare Workers, Render, and Docker:

```bash
npm install youtube-to-s3
npx youtube-to-s3 "https://www.youtube.com/watch?v=jNQXAC9IVRw" --upload-url "$S3_PRESIGNED_PUT_URL" --wait
```

Full Node.js docs: [npm/README.md](npm/README.md) and [npmjs.com/package/youtube-to-s3](https://www.npmjs.com/package/youtube-to-s3).