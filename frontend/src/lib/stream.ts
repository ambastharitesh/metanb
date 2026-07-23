import { getToken } from './api';
import type { Source } from './types';

export interface ChatEvent {
  type:
    | 'status'
    | 'sql'
    | 'token'
    | 'result'
    | 'sources'
    | 'suggestions'
    | 'stance'
    | 'final'
    | 'saved'
    | 'error';
  text?: string;
  sql?: string;
  columns?: string[];
  chart?: any;
  sources?: Source[];
  suggestions?: string[];
  content?: string;
  message_id?: number;
  error?: string;
  stance?: 'defend' | 'concede';
  rationale?: string;
}

export type RetrievalMode = 'light' | 'medium' | 'deep';

/** POST a body to an SSE endpoint and dispatch each `data:` event. */
async function postSse(url: string, body: unknown, onEvent: (e: ChatEvent) => void): Promise<void> {
  const res = await fetch(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${getToken()}`,
    },
    body: JSON.stringify(body),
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

/** POST a question and stream SSE events from the chat engine. */
export async function streamChat(
  chatId: number,
  question: string,
  onEvent: (e: ChatEvent) => void,
  mode: RetrievalMode = 'medium'
): Promise<void> {
  return postSse(`/api/v1/chats/${chatId}/messages`, { question, mode }, onEvent);
}

export interface ChallengeBody {
  verdict: 'reservation' | 'disagree';
  reasons: string[];
  note?: string;
  mode?: RetrievalMode;
}

/** Dispute an assistant message; streams a defense or a corrected answer. */
export async function streamChallenge(
  chatId: number,
  messageId: number,
  body: ChallengeBody,
  onEvent: (e: ChatEvent) => void
): Promise<void> {
  return postSse(`/api/v1/chats/${chatId}/messages/${messageId}/challenge`, body, onEvent);
}
