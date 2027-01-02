// The extension for the Claude app (extension.py packs it). The app speaks with it by lines on its input and output, TrackForge by HTTP:
// it only carries the messages between them. What can be done is asked from TrackForge every time, so the extension needs no update.
'use strict';
const PROTOCOL = 'io.modelcontextprotocol/protocolVersion';
const raw = (process.env.TRACKFORGE_URL || '').trim().replace(/\/+$/, '').replace(/\/mcp$/, '');
const url = (/^https?:\/\//i.test(raw) ? raw : 'http://' + raw) + '/mcp', key = (process.env.TRACKFORGE_KEY || '').trim();
let version = '';                       // what an older client and TrackForge have agreed on

const send = m => process.stdout.write(JSON.stringify(m) + '\n');
// a header may hold only plain ASCII; anything else goes in Base64, as the protocol says
const plain = s => (/^[!-~]([ -~]*[!-~])?$/.test(s) && !/^=\?base64\?.*\?=$/.test(s) ? s : `=?base64?${Buffer.from(s, 'utf8').toString('base64')}?=`);

// a call of a tool that failed is told to the agent as its result, so that it can say it to the person
const failed = (m, text) => {
  if (m.id === undefined) return;
  send(m.method === 'tools/call' ? { jsonrpc: '2.0', id: m.id, result: { resultType: 'complete', content: [{ type: 'text', text }], isError: true } } : { jsonrpc: '2.0', id: m.id, error: { code: -32603, message: text } });
};

async function carry(m) {
  const own = ((m.params || {})._meta || {})[PROTOCOL], h = { 'Content-Type': 'application/json', Accept: 'application/json, text/event-stream', Authorization: `Bearer ${key}` };
  if (own || (version && m.method !== 'initialize')) h['MCP-Protocol-Version'] = own || version;
  if (own) h['Mcp-Method'] = m.method;
  if (own && m.method === 'tools/call') h['Mcp-Name'] = plain(String(m.params.name));
  let r, text, answer;
  try {
    r = await fetch(url, { method: 'POST', headers: h, body: JSON.stringify(m) });
    text = await r.text();
  } catch (e) {
    return failed(m, `TrackForge does not answer at ${url} (${(e.cause && (e.cause.code || e.cause.message)) || e.message}). Is it running, and is its address in the settings of the extension right?`);
  }
  if (m.id === undefined) return;
  try { answer = JSON.parse(text); } catch (e) { /* not from TrackForge */ }
  if (!answer || answer.jsonrpc !== '2.0') {
    return failed(m, r.status === 401 ? 'TrackForge does not know this key. Make a new one in its Settings → Security and put it into the settings of the extension.'
      : r.status === 404 ? 'TrackForge has no key for programs, or it is older than 0.36.0. Keys are made in its Settings → Security.' : `TrackForge answered ${r.status} at ${url}.`);
  }
  if (m.method === 'initialize' && answer.result) version = answer.result.protocolVersion;
  send(answer);
}

require('readline').createInterface({ input: process.stdin }).on('line', line => {
  let m;
  try { m = JSON.parse(line); } catch (e) { return; }
  if (m && typeof m === 'object' && typeof m.method === 'string') carry(m);
});
