export class SuprsonicError extends Error {
  statusCode: number | null;
  payload: unknown;
}

export interface DownloadToBucketOptions {
  uploadUrl: string;
  uploadHeaders?: Record<string, string>;
  webhookUrl?: string;
  quality?: "360" | "480" | "720" | "1080" | "best";
  format?: "mp4" | "mp3" | "m4a";
  startSeconds?: number;
  endSeconds?: number;
  wait?: boolean;
  pollTimeoutMs?: number;
  apiKey?: string;
  baseUrl?: string;
}

export interface BucketDeliveryResult {
  jobId: string | null;
  status: string | null;
  upload: { state?: string; last_answer?: string } | null;
  downloadUrl: string | null;
  filename: string | null;
  filesizeMb: number | null;
  durationSeconds: number | null;
  quality: string | null;
  format: string | null;
  title: string | null;
  creditsUsed: number;
}

export function downloadToBucket(url: string, options: DownloadToBucketOptions): Promise<BucketDeliveryResult>;
export function checkJob(jobId: string, options?: { apiKey?: string; baseUrl?: string }): Promise<Record<string, unknown>>;
export function previewMetadata(url: string, options?: { apiKey?: string; baseUrl?: string }): Promise<Record<string, unknown>>;
