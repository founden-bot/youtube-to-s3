const DEFAULT_BASE_URL = "https://suprsonic.ai";
const USER_AGENT = "youtube-to-s3-npm/0.1.0";
const STARTER_PACK_URL = "https://suprsonic.ai/get-api-key?buy_pack=starter_500&utm_source=youtube-to-s3&utm_medium=npm";

export class SuprsonicError extends Error {
  constructor(message, { statusCode = null, payload = null } = {}) {
    super(message);
    this.name = "SuprsonicError";
    this.statusCode = statusCode;
    this.payload = payload;
  }
}

function resolveKey(apiKey) {
  const key = String(apiKey || process.env.SUPRSONIC_API_KEY || "").trim();
  if (!key) {
    throw new SuprsonicError(
      "Missing SUPRSONIC_API_KEY. Get 25 free credits (no card) at https://suprsonic.ai/get-api-key?utm_source=youtube-to-s3&utm_medium=npm"
    );
  }
  return key;
}

async function postJson(url, body, apiKey, fetchImpl = fetch) {
  const resp = await fetchImpl(url, {
    method: "POST",
    headers: {
      "Authorization": `Bearer ${apiKey}`,
      "Content-Type": "application/json",
      "Accept": "application/json",
      "User-Agent": USER_AGENT,
    },
    body: JSON.stringify(body),
  });
  const text = await resp.text();
  let payload;
  try { payload = JSON.parse(text); } catch { payload = { raw: text }; }
  if (!resp.ok || payload?.success === false) {
    const err = payload?.error || {};
    if (resp.status === 402) {
      throw new SuprsonicError(
        `${err.detail || "Insufficient Suprsonic credits."} Add 500 credits ($9 once, valid 12 months): ${STARTER_PACK_URL}`,
        { statusCode: 402, payload }
      );
    }
    throw new SuprsonicError(
      `${err.title || `HTTP ${resp.status}`}: ${err.detail || text.slice(0, 300)}`,
      { statusCode: resp.status, payload }
    );
  }
  return payload;
}

export async function downloadToBucket(url, options = {}) {
  const {
    uploadUrl,
    uploadHeaders,
    webhookUrl,
    quality = "720",
    format = "mp4",
    startSeconds,
    endSeconds,
    wait = false,
    pollTimeoutMs = 300000,
    apiKey,
    baseUrl = process.env.SUPRSONIC_BASE_URL || DEFAULT_BASE_URL,
    fetchImpl = fetch,
  } = options;

  if (!url) throw new TypeError("url is required");
  if (!uploadUrl) throw new TypeError("uploadUrl (presigned S3/R2/GCS/Azure PUT URL) is required");

  const key = resolveKey(apiKey);
  const endpoint = `${String(baseUrl).replace(/\/+$/, "")}/v1/video/download`;
  const body = {
    url,
    quality: String(quality),
    format: String(format),
    upload_url: uploadUrl,
  };
  if (uploadHeaders) body.upload_headers = uploadHeaders;
  if (webhookUrl) body.webhook_url = webhookUrl;
  if (startSeconds !== undefined) body.start_seconds = Number(startSeconds);
  if (endSeconds !== undefined) body.end_seconds = Number(endSeconds);

  let res = await postJson(endpoint, body, key, fetchImpl);
  let data = res.data || {};
  const deadline = Date.now() + pollTimeoutMs;

  while (wait && data.job_id && (data.status === "processing" || data.upload?.state === "waiting")) {
    if (Date.now() >= deadline) {
      throw new SuprsonicError(`Timed out waiting for upload job ${data.job_id}`);
    }
    const waitMs = Math.min(Math.max(Number(data.retry_after_seconds || 4) * 1000, 1000), 15000);
    await new Promise((r) => setTimeout(r, waitMs));
    res = await postJson(endpoint, { job_id: data.job_id, background: true }, key, fetchImpl);
    data = res.data || {};
  }

  return {
    jobId: data.job_id || null,
    status: data.status || null,
    upload: data.upload || null,
    downloadUrl: data.download_url || null,
    filename: data.filename || null,
    filesizeMb: data.filesize_mb ?? null,
    durationSeconds: data.duration_seconds ?? null,
    quality: data.quality || null,
    format: data.format || null,
    title: data.title || null,
    creditsUsed: res.credits_used ?? 0,
  };
}

export async function checkJob(jobId, options = {}) {
  const {
    apiKey,
    baseUrl = process.env.SUPRSONIC_BASE_URL || DEFAULT_BASE_URL,
    fetchImpl = fetch,
  } = options;
  if (!jobId) throw new TypeError("jobId is required");
  const key = resolveKey(apiKey);
  const endpoint = `${String(baseUrl).replace(/\/+$/, "")}/v1/video/download`;
  const res = await postJson(endpoint, { job_id: jobId, background: true }, key, fetchImpl);
  return res.data || res;
}

export async function previewMetadata(url, options = {}) {
  const {
    apiKey,
    baseUrl = process.env.SUPRSONIC_BASE_URL || DEFAULT_BASE_URL,
    fetchImpl = fetch,
  } = options;
  const key = resolveKey(apiKey);
  const endpoint = `${String(baseUrl).replace(/\/+$/, "")}/v1/video/info`;
  const res = await postJson(endpoint, { url }, key, fetchImpl);
  return res.data || res;
}
