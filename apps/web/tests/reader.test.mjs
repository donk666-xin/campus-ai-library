import test from 'node:test';
import assert from 'node:assert/strict';
import { MAX_CANVAS_PIXELS, renderSize, pageWindow, quoteRange, normalizedRects, emptyLocation } from '../src/lib/reader.ts';
import { safeReturn } from '../src/lib/safe-return.ts';

test('large page navigation is bounded and includes active page', () => {
  for (let p = 1; p <= 2000; p++) {
    const pages = pageWindow(p, 2000);
    assert.ok(pages.length <= 25 && pages.includes(p));
    assert.ok(pages[0] >= 1 && pages.at(-1) <= 2000);
  }
  assert.deepEqual(pageWindow(501, 503), [501, 502, 503]);
});
test('canvas memory is capped for large pages, high zoom and high DPR', () => {
  for (const [width, height] of [[612,792],[20000,30000],[30000,20000]]) {
    for (const zoom of [.5,1,3]) {
      const size = renderSize(width, height, zoom, 4);
      assert.ok(size.width * size.height <= MAX_CANVAS_PIXELS);
      assert.ok(Math.max(width, height) * size.scale <= 4096);
      assert.ok(size.ratio <= 2);
    }
  }
});
test('quote mapping keeps UTF16 indices across whitespace, CJK and emoji', () => {
  const text = '大学 😀 linear\n algebra';
  const span = quoteRange(text, '😀 linear algebra');
  assert.equal(text.slice(...span), '😀 linear\n algebra');
  assert.equal(quoteRange(text, 'not in document'), null);
  assert.equal(quoteRange('repeat repeat', 'repeat'), null);
  assert.equal(quoteRange(text, '   '), null);
});
test('selection rectangles are scale independent, clipped and bounded', () => {
  const box = {left: 10, top: 20, width: 100, height: 200};
  assert.deepEqual(normalizedRects([{left: 20, top: 40, right: 60, bottom: 60}], box), [{x: .1,y:.1,width:.4,height:.1}]);
  const marks = normalizedRects(Array(500).fill({left: -10, top: 0, right: 300, bottom: 500}), box);
  assert.equal(marks.length, 200);
  assert.deepEqual(marks[0], {x:0,y:0,width:1,height:1});
  assert.deepEqual(normalizedRects([{left: 0,top:0,right:0,bottom:0}], box), []);
});
test('page note carries versioned location even without a text selection', () => {
  const anchor = emptyLocation('document', 7, 'hash');
  assert.equal(anchor.document_id, 'document'); assert.equal(anchor.page_number, 7);
  assert.equal(anchor.location.version, 1); assert.deepEqual(anchor.location.rects, []);
});
test('login return links preserve reader location and reject open redirects', () => {
  const path = '/documents/11111111-1111-1111-1111-111111111111/read?chunk_id=abc&page=7';
  assert.equal(safeReturn(path), path);
  for (const value of [null, '//evil.example', '/\\evil.example', 'https://evil.example', 'javascript:alert(1)', '/admin']) assert.equal(safeReturn(value), '/me');
});
