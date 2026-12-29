# YouTube to S3

Save YouTube videos into your own S3 bucket with one command, or with one API call from any language. The file goes
straight into your storage: it never passes through your machine, so a 2 GB video needs no disk, no FFmpeg and no long-running
Lambda. It also works from cloud servers, where YouTube answers most downloaders with "Sign in to confirm you're not a bot".

```bash
pip install youtube-to-s3
uvx suprsonic login     # once: opens the sign-in page. Or: export SUPRSONIC_API_KEY=omk_...

youtube-to-s3 --bucket my-bucket --region eu-west-1 --prefix videos/ links.txt
```

```
on its way     https://www.youtube.com/watch?v=jNQXAC9IVRw (job vdl_3f9c2a71b04e8d5c6a1f0e92)
saved          s3://my-bucket/videos/jNQXAC9IVRw.mp4 (Me at the zoo, 0.6 MB)
```

The same in a container, with your AWS keys from the environment:

```bash
docker run --rm -e SUPRSONIC_API_KEY -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -v "$PWD:/work" \
  suprsonicai/youtube-to-s3 --bucket my-bucket --region eu-west-1 links.txt
```

`links.txt` holds one link a line. A video that is in the bucket already is skipped, so you can run it again for a list that grew.
[Get a key](https://suprsonic.ai/get-api-key?utm_source=youtube-to-s3&utm_medium=readme): 25 free credits once your email is
confirmed, enough for 8 videos, and no card. A video costs 3 credits, its sound alone 2, and one that gives no file costs nothing.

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
| `gave_up` | Your storage refused it. `last_answer` says why, such as `HTTP 403 (SignatureDoesNotMatch)`. The job still gives a `download_url` for a day, at no further cost. |

Or send `webhook_url` in the same call: your server gets one signed message when the file is in the bucket.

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
| `--no-wait` | Hand the links over and stop. The files still arrive. |

The API also takes `start_seconds` and `end_seconds` for one part of a video, and links of TikTok, Instagram, Facebook, X, Vimeo and
1,000+ other sites. Recordings of up to 12 hours and files of up to 2 GB work.

Everything it does: [YouTube to S3 API](https://suprsonic.ai/compare/youtube-to-s3-api?utm_source=youtube-to-s3&utm_medium=readme).
What piping yt-dlp into S3 yourself gives, measured at home and on cloud servers: [four ways tested](https://suprsonic.ai/articles/save-youtube-video-to-s3-python?utm_source=youtube-to-s3&utm_medium=readme)
([`tests/measure.py`](https://github.com/founden-bot/youtube-to-s3/blob/main/tests/measure.py)).
To run yt-dlp in your own AWS account instead, see [yt-dlp-aws-lambda](https://github.com/founden-bot/yt-dlp-aws-lambda). For
examples in eight languages, see [youtube-video-download-api](https://github.com/founden-bot/youtube-video-download-api).

Download what you have the right to keep. Private, members-only and removed videos give no file and cost nothing.

MIT licence. Made by [Suprsonic](https://suprsonic.ai/?utm_source=youtube-to-s3&utm_medium=readme).
