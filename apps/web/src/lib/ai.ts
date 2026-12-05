import { consumeAIStream } from './ai-stream';
import { getCsrfToken } from './api';
export type AIConfig = {id: string; provider: string; endpoint: string; model: string; enabled: boolean; is_default: boolean; has_credential: boolean};
export type AIProvider = {provider: string; endpoint: string; allowed: boolean; supports_embedding: boolean};
export type AIRequest = {config_id?: string; operation: 'chat' | 'explain' | 'summarize' | 'translate'; messages?: {role: 'user' | 'assistant'; content: string}[]; text?: string; language?: string};
export async function streamChat(request: AIRequest, signal: AbortSignal, delta: (text: string) => void) {
  const response = await fetch('/api/v1/ai/stream', {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-CSRF-Token': getCsrfToken()}, body: JSON.stringify(request), signal});
  if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(typeof body.detail === 'string' ? body.detail : 'AI 请求失败'); }
  if (!response.body) throw new Error('浏览器未提供流式响应');
  await consumeAIStream(response.body, delta);
}
