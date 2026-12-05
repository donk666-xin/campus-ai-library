import test from 'node:test';
import assert from 'node:assert/strict';
import { consumeAIStream } from '../src/lib/ai-stream.ts';

function response(wire) {
  const bytes = new TextEncoder().encode(wire);
  return new ReadableStream({start(controller) { for(const byte of bytes) controller.enqueue(new Uint8Array([byte])); controller.close(); }});
}
test('AI streaming reassembles UTF8 and split SSE frames', async () => {
  let result = '';
  await consumeAIStream(response('data: {"type":"delta","text":"你好😀"}\n\ndata: {"type":"delta","text":" world"}\n\ndata: {"type":"done"}\n\n'), text => result += text);
  assert.equal(result, '你好😀 world');
});
test('AI streaming requires an explicit done event', async () => {
  await assert.rejects(consumeAIStream(response('data: {"type":"delta","text":"partial"}\n\n'), () => {}), /中断/);
});
test('AI stream errors surface as errors instead of successful answers', async () => {
  await assert.rejects(consumeAIStream(response('data: {"type":"error","code":"PROVIDER_AUTH_FAILED"}\n\n'), () => {}), /PROVIDER_AUTH_FAILED/);
});
test('AI stream reader cancels its source after done', async () => {
  let cancelled = false;
  const source = new ReadableStream({start(c) {c.enqueue(new TextEncoder().encode('data: {"type":"done"}\n\n'));}, cancel() {cancelled = true;}});
  await consumeAIStream(source, () => {});
  assert.ok(cancelled);
});

test('interrupted reading preserves delivered partial text and reports failure', async () => {
  let partial = '';
  const source = new ReadableStream({start(c) {
    c.enqueue(new TextEncoder().encode('data: {"type":"delta","text":"已接收的解释"}\n\n'));
  }, pull(c) {c.error(new DOMException('Stopped', 'AbortError'));}});
  await assert.rejects(consumeAIStream(source, text => partial += text), {name: 'AbortError'});
  assert.equal(partial, '已接收的解释');
});

test('history storage failure after deltas cannot look like a successful reading turn', async () => {
  let partial = '';
  await assert.rejects(consumeAIStream(response('data: {"type":"delta","text":"partial"}\n\ndata: {"type":"error","code":"HISTORY_UNAVAILABLE"}\n\n'), text => partial += text), /HISTORY_UNAVAILABLE/);
  assert.equal(partial, 'partial');
});
