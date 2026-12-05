import { consumeAIStream } from './ai-stream';
import { getCsrfToken } from './api';
import type { ReaderLocation } from './reader';

export type ReadingOperation = 'chat' | 'explain' | 'summarize' | 'translate';
export type ReadingScope = 'selection' | 'page' | 'section' | 'document' | 'library';
export type Citation = {document_id: string; document_title: string; page_number: number | null; chunk_id: string; section: string; snippet: string; href: string};
export type ReadingLaunch = {anchor: ReaderLocation; operation: ReadingOperation; nonce: number};
export type Conversation = {id: string; created_at: string};
export type ReadingTurn = {id: string; source_turn_id: string | null; status: 'QUEUED' | 'RUNNING' | 'COMPLETE' | 'STOPPED' | 'FAILED'; question: string; operation: ReadingOperation; scope: ReadingScope; model: string; answer: string; error_code: string | null; created_at: string; context: {estimated_input_tokens: number; token_budget: number; output_tokens: number; truncated: boolean; partial_document: boolean; pages: number[]; citations?: Citation[]; indexed?: boolean}};
export function relatedURL(quote: string) {
  return `/documents?q=${encodeURIComponent(quote.trim().slice(0, 200))}`;
}
export async function streamReading(turn: string, signal: AbortSignal, delta: (text: string) => void) {
  const response = await fetch(`/api/v1/ai/reading/turns/${turn}/stream`, {method: 'POST', credentials: 'same-origin', headers: {'X-CSRF-Token': getCsrfToken()}, signal});
  if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(typeof body.detail === 'string' ? body.detail : 'AI 请求失败'); }
  if (!response.body) throw new Error('浏览器未提供流式响应');
  await consumeAIStream(response.body, delta);
}
