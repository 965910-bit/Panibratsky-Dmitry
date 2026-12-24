// Post one review draft to the telegram-review Worker /intake endpoint.
// Uses global fetch (undici) — the same transport as telegram-review
// queue-producer.mjs, which authenticates successfully from GitHub Actions.
// Reads the JSON payload ({text, source_url}) from stdin; prints {"code":..,"body":..}
// where body is a whitespace-normalised prefix of the response (never secrets).
const endpoint = process.env.REVIEW_INTAKE_URL || 'https://scm-telegram-review.965910.workers.dev/intake';
const secret = process.env.REVIEW_INTAKE_SECRET || '';

let payload;
try {
  payload = await new Promise((resolve, reject) => {
    const chunks = [];
    process.stdin.on('data', chunk => chunks.push(chunk));
    process.stdin.on('end', () => resolve(Buffer.concat(chunks).toString('utf8')));
    process.stdin.on('error', reject);
  });
} catch (error) {
  console.log(JSON.stringify({code: 0, body: `stdin: ${String(error?.message || error)}`.slice(0, 200)}));
  process.exit(0);
}

let out;
try {
  const response = await fetch(endpoint, {
    method: 'POST',
    headers: {'content-type': 'application/json', authorization: `Bearer ${secret}`},
    body: payload,
    redirect: 'error',
    signal: AbortSignal.timeout(20000),
  });
  const text = (await response.text()).replace(/\s+/g, ' ').slice(0, 200);
  out = {code: response.status, body: text};
} catch (error) {
  out = {code: 0, body: String(error?.message || error).replace(/\s+/g, ' ').slice(0, 200)};
}
console.log(JSON.stringify(out));
