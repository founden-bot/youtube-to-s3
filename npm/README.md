# youtube-to-s3 (Node.js / TypeScript)

Download public **YouTube, TikTok, Instagram Reels, Facebook, X (Twitter), and 1,000+ site** videos directly into your own **Amazon S3, Cloudflare R2, Google Cloud Storage, Backblaze B2, or Azure Blob** bucket using a presigned `upload_url`.

- **Zero server disk or egress:** Suprsonic fetches the video (bypassing cloud-IP YouTube bot walls) and `PUT`s the finished MP4, MP3, or M4A straight to your bucket. We never receive your AWS/R2 keys.
- **Zero runtime dependencies:** Node.js 18+ built-in `fetch` only. Works on AWS Lambda, Vercel Functions, Cloudflare Workers, Render, Railway, and Docker.
- **Frame-accurate clipping built in:** Pass `startSeconds` and `endSeconds` (up to 180s) to send only a clip to S3/R2. Up to 50 clips from the same video within 24 hours at the same quality and format cost **3 credits total**.

## Install

```bash
npm install youtube-to-s3
```

Get a free API key with **25 free credits** (no card): [suprsonic.ai/get-api-key](https://suprsonic.ai/get-api-key?utm_source=youtube-to-s3&utm_medium=npm).

## Quickstart (Node.js + AWS S3 / Cloudflare R2 Presigned PUT)

```js
import { S3Client, PutObjectCommand } from "@aws-sdk/client-s3";
import { getSignedUrl } from "@aws-sdk/s3-request-presigner";
import { downloadToBucket } from "youtube-to-s3";

const s3 = new S3Client({ region: "us-east-1" });
const uploadUrl = await getSignedUrl(
  s3,
  new PutObjectCommand({ Bucket: "my-media-bucket", Key: "videos/demo.mp4", ContentType: "video/mp4" }),
  { expiresIn: 3600 }
);

const job = await downloadToBucket("https://www.youtube.com/watch?v=jNQXAC9IVRw", {
  uploadUrl,
  quality: "720",
  format: "mp4",
  webhookUrl: "https://api.example.com/webhooks/video-ready",
  wait: true,
});
console.log(job.jobId, job.upload);
```

## CLI Usage

```bash
export SUPRSONIC_API_KEY="omk_..."
npx youtube-to-s3 "https://www.youtube.com/watch?v=jNQXAC9IVRw" --upload-url "$S3_PRESIGNED_PUT_URL" --quality 720 --format mp4 --wait
```

## Pricing

| Option | Price | Credits & Capacity | Link |
|---|---|---|---|
| Free signup | $0 | 25 credits (~8 MP4s or 12 audio files) | [Get API Key](https://suprsonic.ai/get-api-key?utm_source=youtube-to-s3&utm_medium=npm) |
| Starter Pack | $9 once | 500 credits (~166 MP4s or 250 audio, valid 12 months) | [Buy $9 Pack](https://suprsonic.ai/get-api-key?buy_pack=starter_500&utm_source=youtube-to-s3&utm_medium=npm) |
| Builder Pack | $25 once | 2,000 credits (~666 MP4s or 1,000 audio, valid 12 months) | [Buy $25 Pack](https://suprsonic.ai/get-api-key?buy_pack=builder_2000&utm_source=youtube-to-s3&utm_medium=npm) |
| Pro Plan | $29/mo | 2,000 credits/mo (7-day free trial) | [See Plans](https://suprsonic.ai/plans?plan=pro&utm_source=youtube-to-s3&utm_medium=npm) |

Failed calls always cost 0 credits. Python CLI + GitHub Action + Docker image also available: `pip install youtube-to-s3` (`https://github.com/founden-bot/youtube-to-s3`).

MIT licensed. Made by [Suprsonic](https://suprsonic.ai/apis/video-download?utm_source=youtube-to-s3&utm_medium=npm).
