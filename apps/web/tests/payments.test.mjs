import test from 'node:test';
import assert from 'node:assert/strict';
import { minorUnits, displayAmount, tipLabels } from '../src/lib/tips.ts';

test('amount input converts decimal text to exact minor units', () => {
  for (const [value, expected] of [['0.01', 1], ['0.29', 29], ['1.1', 110], ['19.99', 1999], ['1000', 100000], [' 2.50 ', 250]]) {
    assert.equal(minorUnits(value), expected);
  }
});

test('amount input rejects invalid precision, exponent, signs and out-of-range values', () => {
  for (const value of ['', '0', '0.00', '-1', '+1', '1e2', 'NaN', 'Infinity', '.50', '1.', '1.001', '1,000', '1000.01', '10000', '￥1', '1 0']) {
    assert.equal(minorUnits(value), null, value);
  }
});

test('order display preserves currency and integer minor units', () => {
  assert.equal(displayAmount({amount_minor: 29, currency: 'CNY'}), '0.29 CNY');
  assert.equal(displayAmount({amount_minor: 100000, currency: 'USD'}), '1000.00 USD');
  assert.deepEqual(Object.keys(tipLabels).sort(), ['CANCELLED', 'CREATED', 'FAILED', 'PAID', 'PENDING', 'REFUNDED']);
});
