import { getToken } from './api';
import type { Source } from './types';

export interface ChatEvent {
  type: 'status' | 'sql' | 'token' | 'result' | 'sources' | 'final' | 'saved' | 'error';
  text?: string;
  sql?: string;
  columns?: string[];
  chart?: any;
  sources?: Source[];
  content?: string;
  message_id?: number;
  error?: string;
}

/** POST a question and stream SSE events from the chat engine. */
export async function streamChat(
  chatId: number,
  question: string,
  onEvent: (e: ChatEvent) => void
): Promise<void> {
  const res = await fetch(`/api/v1/chats/${chatId}/messages`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${getToken()}`,
    },
    body: JSON.stringify({ question }),
  });

  if (!res.ok || !res.body) {
    throw new Error(`Request failed (${res.status})`);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      const line = part.trim();
      if (!line.startsWith('data:')) continue;
      try {
        onEvent(JSON.parse(line.slice(5).trim()) as ChatEvent);
      } catch {
        /* ignore malformed chunk */
      }
    }
  }
}
