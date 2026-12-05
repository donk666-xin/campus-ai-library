export async function consumeAIStream(body: ReadableStream<Uint8Array>, delta: (text: string) => void) {
  const reader = body.getReader(), decoder = new TextDecoder();
  let pending = '', done = false;
  try {
    while (!done) {
      const result = await reader.read();
      pending += decoder.decode(result.value, {stream: !result.done});
      let boundary: number;
      while ((boundary = pending.indexOf('\n\n')) >= 0) {
        const event = pending.slice(0, boundary); pending = pending.slice(boundary + 2);
        if (!event.startsWith('data: ')) continue;
        const data = JSON.parse(event.slice(6)) as {type: string; text?: string; code?: string};
        if (data.type === 'error') throw new Error(`AI 请求失败（${data.code ?? 'UNKNOWN'}），请检查配置或稍后重试。`);
        if (data.type === 'done') done = true;
        if (data.type === 'delta' && data.text) delta(data.text);
      }
      if (result.done) break;
    }
    if (!done) throw new Error('AI 响应中断，请重试。');
  } finally { await reader.cancel().catch(() => {}); reader.releaseLock(); }
}
