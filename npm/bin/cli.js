#!/usr/bin/env node
import { checkJob, downloadToBucket } from "../index.js";

const args = process.argv.slice(2);
if (!args.length || args.includes("--help") || args.includes("-h")) {
  console.log(`Usage:
  youtube-to-s3 <video-url> --upload-url <presigned-put-url> [--quality 720] [--format mp4|mp3|m4a] [--start 15] [--end 45] [--webhook <url>] [--wait]
  youtube-to-s3 --job-id <vdl_...>

Environment:
  SUPRSONIC_API_KEY   Get 25 free credits at https://suprsonic.ai/get-api-key`);
  process.exit(0);
}

function flag(name) {
  const idx = args.indexOf(name);
  return idx >= 0 ? args[idx + 1] : undefined;
}

try {
  const jobId = flag("--job-id");
  if (jobId) {
    const out = await checkJob(jobId, { apiKey: flag("--api-key") });
    console.log(JSON.stringify(out, null, 2));
  } else {
    const url = args[0];
    const out = await downloadToBucket(url, {
      uploadUrl: flag("--upload-url"),
      webhookUrl: flag("--webhook"),
      quality: flag("--quality") || "720",
      format: flag("--format") || "mp4",
      startSeconds: flag("--start") !== undefined ? Number(flag("--start")) : undefined,
      endSeconds: flag("--end") !== undefined ? Number(flag("--end")) : undefined,
      wait: args.includes("--wait"),
      apiKey: flag("--api-key"),
    });
    console.log(JSON.stringify(out, null, 2));
  }
} catch (err) {
  console.error("Error:", err.message);
  process.exit(1);
}
