"""Execute the packaged UI functions against deterministic job and review responses."""
import shutil
import subprocess

import pytest

from thermoai.ui import render_ui_html


def test_review_and_job_lifecycle(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is needed to execute the bundled browser functions")
    html = render_ui_html()
    bundle = html.split('<script type="module">', 1)[1].split("</script>", 1)[0]
    script = tmp_path / "ui.mjs"
    script.write_text(bundle, encoding="utf8")
    subprocess.run([node, "--check", str(script)], check=True, timeout=30)

    def function(name):
        start = bundle.index("function " + name + "(")
        if bundle[start - 6:start] == "async ":
            start -= 6
        return bundle[start:bundle.index("\n}", start) + 2]

    js = "\n".join(function(name) for name in (
        "fetchAllRunDetections", "subscribeJobLifecycle", "meetsDeltaThreshold", "useActionJobs"
    ))
    js += r"""
import assert from "node:assert/strict";
let calls = 0;
let api = async () => ({items: [{id: ++calls}], next_cursor: calls === 27 ? null : String(calls)});
const qs = () => "";
const normalizeDetectionRecord = row => row;
assert.equal((await fetchAllRunDetections("run")).length, 27);
api = async () => ({items: [{id: 1}], next_cursor: "repeated"});
await assert.rejects(fetchAllRunDetections("run"), /stalled/);
for (const [value, min, expected] of [[null, null, true], [null, 0, false], [1, 2, false],
                                      [2, 2, true], [3, 2, true], ["", 0, false]]) {
    assert.equal(meetsDeltaThreshold(value, min), expected);
}
let tick, resolve, stopped = 0, notices = [], cleanup;
let authToken = "hosted";
const getAuthToken = () => authToken;
const isTabVisible = () => true;
const setInterval = cb => { tick = cb; return 1; };
const clearInterval = () => { stopped++; };
const import_react = {useRef: current => ({current}), useEffect: cb => { cleanup = cb(); }};
// 1. Authenticated SSE-first streaming path (Node 20+ fetch + AbortController):
//    proves duplicate jobId registration spawns exactly 1 watcher & 1 completion notice.
let sseCalls = 0, sseAborted = 0;
const origFetch = globalThis.fetch;
globalThis.fetch = async (url, opts) => {
    sseCalls++;
    assert.equal(url, "/api/v1/jobs/job-sse/events/stream");
    assert.equal(opts.headers.Authorization, "Bearer hosted");
    opts.signal?.addEventListener("abort", () => { sseAborted++; });
    const enc = new TextEncoder();
    let sent = false;
    return {
        ok: true,
        body: {
            getReader() {
                return {
                    async read() {
                        if (!sent) {
                            sent = true;
                            return { value: enc.encode('data: {"status":"completed","message":"done"}\n\n'), done: false };
                        }
                        return { value: undefined, done: true };
                    }
                };
            }
        }
    };
};
const watchSse = useActionJobs((...args) => notices.push(args));
const sseResp = {tool:"train_from_make_data_job", result:{job_id:"job-sse"}};
watchSse(sseResp);
watchSse(sseResp);
await new Promise(done => setImmediate(done));
await new Promise(done => setImmediate(done));
assert.equal(sseCalls, 1);
assert.equal(notices.length, 1);
assert.equal(sseAborted, 1);
cleanup();
// 2. Polling fallback path (unauthenticated / no EventSource):
//    proves identical jobId dedup, single poll call, and single clearInterval on terminal status.
globalThis.fetch = origFetch;
authToken = "";
notices = [];
stopped = 0;
calls = 0;
api = () => new Promise(done => { calls++; resolve = done; });
const watch = useActionJobs((...args) => notices.push(args));
const response = {tool:"train_from_make_data_job", result:{job_id:"job"}};
watch(response);
watch(response);
await tick();
assert.equal(calls, 1);
resolve({status:"completed"});
await new Promise(done => setImmediate(done));
assert.equal(notices.length, 1);
assert.equal(stopped, 1);
cleanup();
assert.equal(stopped, 1);
"""
    # Exercise the sidebar's failed-send recovery with a new attachment added mid-flight.
    send = bundle.split("async function sendVlm(", 1)[1].split("\n\t}", 1)[0]
    js += "\nasync function sendVlm(" + send + "\n}\n"
    js += r"""
const vlmInput = "inspect", vlmBusy = false, vlmAtts = [{ id: "one" }];
const selectedBox = null, activeJobId = null, ensureUuid = () => "session";
let input = vlmInput, attachments = vlmAtts, body;
const setVlmInput = value => { input = typeof value === "function" ? value(input) : value; };
const setVlmAtts = value => { attachments = typeof value === "function" ? value(attachments) : value; };
const setVlmBusy = () => {}, setVlmMsgs = () => {};
const post = async (url, data) => {
    body = {url, data};
    attachments = [{id: "two"}];
    throw new Error("connection lost");
};
await sendVlm();
assert.equal(body.url, "/api/v1/vlm/chat");
assert.deepEqual(body.data.attachment_ids, ["one"]);
assert.equal(input, "inspect");
assert.deepEqual(attachments.map(x => x.id), ["one","two"]);
"""
    script.write_text(js, encoding="utf8")
    subprocess.run([node, str(script)], check=True, timeout=30)
