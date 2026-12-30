import test from "node:test";
import assert from "node:assert/strict";
import { downloadToBucket, checkJob, SuprsonicError } from "../index.js";

test("downloadToBucket sends upload_url and polls when wait=true", async () => {
  let calls = 0;
  const mockFetch = async (url, init) => {
    calls++;
    const body = JSON.parse(init.body);
    if (calls === 1) {
      assert.equal(body.upload_url, "https://bucket.s3.amazonaws.com/v.mp4?sig=1");
      assert.equal(body.start_seconds, 10);
      assert.equal(body.end_seconds, 40);
      return new Response(JSON.stringify({
        success: true,
        credits_used: 0,
        data: { job_id: "vdl_123", status: "processing", retry_after_seconds: 1, upload: { state: "waiting" } },
      }), { status: 200 });
    }
    assert.equal(body.job_id, "vdl_123");
    return new Response(JSON.stringify({
      success: true,
      credits_used: 3,
      data: { job_id: "vdl_123", status: "done", upload: { state: "delivered" }, filename: "v.mp4" },
    }), { status: 200 });
  };
  const out = await downloadToBucket("https://youtu.be/abc", {
    uploadUrl: "https://bucket.s3.amazonaws.com/v.mp4?sig=1",
    startSeconds: 10,
    endSeconds: 40,
    wait: true,
    apiKey: "omk_test",
    fetchImpl: mockFetch,
  });
  assert.equal(out.jobId, "vdl_123");
  assert.equal(out.upload.state, "delivered");
  assert.equal(out.creditsUsed, 3);
});

test("downloadToBucket surfaces 402 starter pack checkout link", async () => {
  const mockFetch = async () => new Response(JSON.stringify({
    success: false,
    error: { title: "Insufficient credits", detail: "Need 3 credits" },
  }), { status: 402 });
  await assert.rejects(
    () => downloadToBucket("https://youtu.be/abc", { uploadUrl: "https://s3/put", apiKey: "omk_test", fetchImpl: mockFetch }),
    (err) => err instanceof SuprsonicError && err.statusCode === 402 && err.message.includes("buy_pack=starter_500")
  );
});
