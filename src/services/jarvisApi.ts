import * as SecureStore from 'expo-secure-store';

const API_URL_KEY = 'jarvis.api.url';
const API_TOKEN_KEY = 'jarvis.api.token';
const ACTIVE_CONVERSATION_KEY = 'jarvis.conversation.active';

export type ChatMessage = {
  id: string;
  role: 'assistant' | 'user';
  text: string;
};

export type StoredConversation = {
  id: string;
  created_at: string;
  updated_at: string;
  preview: string | null;
};

export type StoredMemory = {
  id: string;
  content: string;
  category: string;
  created_at: string;
  updated_at: string;
};

export type BackendStatus = {
  configured: boolean;
  model: string;
};

export type ConnectionSettings = {
  apiUrl: string;
  accessToken: string;
};

export class JarvisApiError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(message: string, status = 0, code = 'request_failed') {
    super(message);
    this.name = 'JarvisApiError';
    this.status = status;
    this.code = code;
  }
}

function normalizeApiUrl(value: string): string {
  const trimmed = value.trim().replace(/\/+$/, '');
  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new JarvisApiError('Enter a valid secure backend URL.');
  }

  if (
    parsed.protocol !== 'https:'
    || !parsed.hostname
    || parsed.username
    || parsed.password
    || parsed.search
    || parsed.hash
  ) {
    throw new JarvisApiError('Use an HTTPS backend URL without embedded credentials.');
  }
  return trimmed;
}

export async function loadConnectionSettings(): Promise<ConnectionSettings> {
  const [apiUrl, accessToken] = await Promise.all([
    SecureStore.getItemAsync(API_URL_KEY),
    SecureStore.getItemAsync(API_TOKEN_KEY),
  ]);
  return {
    apiUrl: apiUrl ?? process.env.EXPO_PUBLIC_JARVIS_API_URL?.trim() ?? '',
    accessToken: accessToken ?? '',
  };
}

export async function saveConnectionSettings(
  apiUrl: string,
  accessToken: string,
): Promise<ConnectionSettings> {
  const normalizedUrl = normalizeApiUrl(apiUrl);
  const normalizedToken = accessToken.trim();
  if (normalizedToken.length < 32 || /\s/.test(normalizedToken)) {
    throw new JarvisApiError('The backend access token must be at least 32 characters.');
  }
  await Promise.all([
    SecureStore.setItemAsync(API_URL_KEY, normalizedUrl),
    SecureStore.setItemAsync(API_TOKEN_KEY, normalizedToken),
  ]);
  return { apiUrl: normalizedUrl, accessToken: normalizedToken };
}

export async function clearConnectionSettings(): Promise<void> {
  await Promise.all([
    SecureStore.deleteItemAsync(API_URL_KEY),
    SecureStore.deleteItemAsync(API_TOKEN_KEY),
  ]);
}

export async function loadActiveConversationId(): Promise<string | null> {
  return SecureStore.getItemAsync(ACTIVE_CONVERSATION_KEY);
}

export async function saveActiveConversationId(id: string | null): Promise<void> {
  if (id) {
    await SecureStore.setItemAsync(ACTIVE_CONVERSATION_KEY, id);
    return;
  }
  await SecureStore.deleteItemAsync(ACTIVE_CONVERSATION_KEY);
}

async function requestJson<T>(
  settings: ConnectionSettings,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const apiUrl = normalizeApiUrl(settings.apiUrl);
  const token = settings.accessToken.trim();
  if (token.length < 32 || /\s/.test(token)) {
    throw new JarvisApiError('Connect your secure JARVIS backend in Settings.');
  }

  let response: Response;
  try {
    response = await fetch(`${apiUrl}${path}`, {
      ...init,
      headers: {
        Accept: 'application/json',
        Authorization: `Bearer ${token}`,
        ...(init.body ? { 'Content-Type': 'application/json' } : {}),
        ...init.headers,
      },
    });
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      throw new JarvisApiError('Request stopped. Retry when you’re ready.');
    }
    throw new JarvisApiError('Could not reach the JARVIS backend. Check your connection and retry.');
  }

  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const errorBody =
      typeof body === 'object' && body !== null
        ? (body as { message?: unknown; error?: unknown })
        : {};
    const message =
      typeof errorBody.message === 'string'
        ? errorBody.message
        : response.status === 401
          ? 'The backend did not accept its access token. Check Settings.'
          : response.status === 429
            ? 'JARVIS is receiving too many requests. Wait a moment and retry.'
            : 'JARVIS could not complete that request. Please retry.';
    throw new JarvisApiError(
      message,
      response.status,
      typeof errorBody.error === 'string' ? errorBody.error : 'request_failed',
    );
  }
  return body as T;
}

export async function sendChat(
  settings: ConnectionSettings,
  input: {
    conversationId: string | null;
    turnId: string;
    message: string;
  },
  signal: AbortSignal,
): Promise<{ conversation_id: string; turn_id: string; reply: string; created_at: string }> {
  return requestJson(settings, '/api/v1/chat', {
    method: 'POST',
    signal,
    body: JSON.stringify({
      conversation_id: input.conversationId,
      turn_id: input.turnId,
      message: input.message,
    }),
  });
}

export async function fetchBackendStatus(
  settings: ConnectionSettings,
): Promise<BackendStatus> {
  return requestJson(settings, '/api/v1/ai/status');
}

export async function fetchConversation(
  settings: ConnectionSettings,
  conversationId: string,
): Promise<{ id: string; messages: Array<{ role: 'user' | 'assistant'; content: string }> }> {
  const result = await requestJson<{
    conversation: { id: string; messages: Array<{ role: 'user' | 'assistant'; content: string }> };
  }>(settings, `/api/v1/conversations/${encodeURIComponent(conversationId)}`);
  return result.conversation;
}

export async function fetchConversations(
  settings: ConnectionSettings,
): Promise<StoredConversation[]> {
  const result = await requestJson<{ conversations: StoredConversation[] }>(
    settings,
    '/api/v1/conversations',
  );
  return result.conversations;
}

export async function deleteConversation(
  settings: ConnectionSettings,
  conversationId: string,
): Promise<void> {
  await requestJson(settings, `/api/v1/conversations/${encodeURIComponent(conversationId)}`, {
    method: 'DELETE',
  });
}

export async function fetchMemories(settings: ConnectionSettings): Promise<StoredMemory[]> {
  const result = await requestJson<{ memories: StoredMemory[] }>(
    settings,
    '/api/v1/memories',
  );
  return result.memories;
}

export async function saveMemory(
  settings: ConnectionSettings,
  memory: { id?: string; content: string; category: string },
): Promise<StoredMemory> {
  const editing = Boolean(memory.id);
  const result = await requestJson<{ memory: StoredMemory }>(
    settings,
    editing ? `/api/v1/memories/${encodeURIComponent(memory.id!)}` : '/api/v1/memories',
    {
      method: editing ? 'PUT' : 'POST',
      body: JSON.stringify({
        content: memory.content,
        category: memory.category,
        confirmed: true,
      }),
    },
  );
  return result.memory;
}

export async function deleteMemory(
  settings: ConnectionSettings,
  memoryId: string,
): Promise<void> {
  await requestJson(settings, `/api/v1/memories/${encodeURIComponent(memoryId)}`, {
    method: 'DELETE',
  });
}
