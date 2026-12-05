export type TipOrder = {
  id: string; payer_id: string; recipient_id: string; resource_id: string;
  amount_minor: number; currency: string; provider: string; provider_transaction_id: string | null;
  status: 'CREATED' | 'PENDING' | 'PAID' | 'FAILED' | 'CANCELLED' | 'REFUNDED';
  created_at: string; completed_at: string | null; sandbox: boolean;
};
export const tipLabels = {CREATED: '已创建', PENDING: '待支付', PAID: '已支付', FAILED: '失败', CANCELLED: '已取消', REFUNDED: '已退款'};
export function minorUnits(value: string): number | null {
  if (!/^\d{1,4}(\.\d{1,2})?$/.test(value.trim())) return null;
  const [whole, fraction = ''] = value.trim().split('.');
  const amount = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
  return amount >= 1 && amount <= 100000 ? amount : null;
}
export function displayAmount(order: Pick<TipOrder, 'amount_minor' | 'currency'>) {
  return `${(order.amount_minor / 100).toFixed(2)} ${order.currency}`;
}
