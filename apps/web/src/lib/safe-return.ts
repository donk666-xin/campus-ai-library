export function safeReturn(value: string | null) {
  // Only allow same-site resource reader links, including their location parameters.
  return value && /^\/documents\/[a-f0-9-]{36}\/read(?:\?[^\\\r\n]*)?$/.test(value) ? value : '/me';
}
