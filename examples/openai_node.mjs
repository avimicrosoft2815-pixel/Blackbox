// One model call from Node, through the standalone gateway — no npm package, no Python in the request path.
//
//   blackbox proxy --port 8787 --data-dir ./data --upstream openai=https://api.openai.com@/openai &
//   export OPENAI_API_KEY=...
//   export BLACKBOX_BASE=http://127.0.0.1:8787/openai/v1
//   export BLACKBOX_RUN_ID=r_0123456789abcdef      # optional: the gateway's own ready line prints one
//   node examples/openai_node.mjs
//
// The gateway exports exactly these variables when it prints its ready line (`blackbox proxy --json` gives them as
// JSON), so a shell script can `eval "$(blackbox proxy ... | ...)"` or just read them off the terminal.
//
// `x-blackbox-run` is what ties this call to a run id. The gateway strips every `x-blackbox-*` header before
// forwarding, so nothing internal reaches the provider, and the header is only read by the gateway.

const base = process.env.BLACKBOX_BASE || "http://127.0.0.1:8787/openai/v1";
const apiKey = process.env.OPENAI_API_KEY;
if (!apiKey) {
  console.log("skipped: OPENAI_API_KEY is not set");
  process.exit(0);
}

const headers = { "content-type": "application/json", authorization: `Bearer ${apiKey}` };
if (process.env.BLACKBOX_RUN_ID) headers["x-blackbox-run"] = process.env.BLACKBOX_RUN_ID;

const response = await fetch(`${base}/chat/completions`, {
  method: "POST",
  headers,
  body: JSON.stringify({
    model: "gpt-4o-mini",
    messages: [{ role: "user", content: "Say hello in one short sentence." }],
  }),
});

if (!response.ok) {
  console.error(`upstream answered ${response.status}: ${await response.text()}`);
  process.exit(1);
}
const payload = await response.json();
console.log("model said:", payload.choices?.[0]?.message?.content ?? JSON.stringify(payload));
