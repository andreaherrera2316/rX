// infrastructure/WebSocketClient.ts — WebSocket connection with auto-reconnect
//
// Pure TypeScript. Manages two WebSocket connections:
//   1. Audio WS (/ws/audio) — binary frames (PCM in/out)
//   2. Events WS (/ws/events) — JSON text frames (brain events)

import { eventNotifier } from './EventNotifier';

const RECONNECT_DELAY = 2000;

function getBaseUrl(): string {
  if (typeof window === 'undefined') return '';
  // In production: same host as page (Pi at 192.168.4.1:8080)
  // In dev: can override with ?host=192.168.4.1:8080
  const params = new URLSearchParams(window.location.search);
  const host = params.get('host');
  if (host) return host;
  return window.location.host;
}

// ── Events WebSocket ────────────────────────────────────────────────────────

let eventsWs: WebSocket | null = null;
let eventsReconnectTimer: ReturnType<typeof setTimeout> | null = null;

export function connectEvents(): void {
  if (eventsWs?.readyState === WebSocket.OPEN) return;

  const url = `ws://${getBaseUrl()}/ws/events`;
  eventsWs = new WebSocket(url);

  eventsWs.onopen = () => {
    console.log('[ws/events] connected');
    eventNotifier.emit('connection', { connected: true });
  };

  eventsWs.onmessage = (e) => {
    try {
      const data = JSON.parse(e.data);
      const type = data.type;
      if (type) {
        eventNotifier.emit(type, data);
      }
    } catch (err) {
      console.error('[ws/events] parse error:', err);
    }
  };

  eventsWs.onclose = () => {
    console.log('[ws/events] disconnected');
    eventNotifier.emit('connection', { connected: false });
    eventsReconnectTimer = setTimeout(connectEvents, RECONNECT_DELAY);
  };

  eventsWs.onerror = () => {
    eventsWs?.close();
  };
}

export function disconnectEvents(): void {
  if (eventsReconnectTimer) clearTimeout(eventsReconnectTimer);
  eventsWs?.close();
  eventsWs = null;
}

// ── Audio WebSocket ─────────────────────────────────────────────────────────

let audioWs: WebSocket | null = null;
let audioReconnectTimer: ReturnType<typeof setTimeout> | null = null;
let onAudioReceived: ((data: ArrayBuffer) => void) | null = null;

export function connectAudio(
  onTtsAudio: (data: ArrayBuffer) => void,
): void {
  if (audioWs?.readyState === WebSocket.OPEN) return;

  onAudioReceived = onTtsAudio;
  const url = `ws://${getBaseUrl()}/ws/audio`;
  audioWs = new WebSocket(url);
  audioWs.binaryType = 'arraybuffer';

  audioWs.onopen = () => {
    console.log('[ws/audio] connected, sending handshake');
    // Send handshake
    audioWs!.send(JSON.stringify({
      id: `phone-${Date.now()}`,
      format: 'pcm_16bit_16khz',
      type: 'phone',
    }));
  };

  audioWs.onmessage = (e) => {
    if (e.data instanceof ArrayBuffer && onAudioReceived) {
      onAudioReceived(e.data);
    }
  };

  audioWs.onclose = () => {
    console.log('[ws/audio] disconnected');
    audioReconnectTimer = setTimeout(
      () => connectAudio(onAudioReceived!), RECONNECT_DELAY);
  };

  audioWs.onerror = () => {
    audioWs?.close();
  };
}

export function disconnectAudio(): void {
  if (audioReconnectTimer) clearTimeout(audioReconnectTimer);
  audioWs?.close();
  audioWs = null;
}

export function sendAudioChunk(data: ArrayBuffer): void {
  if (audioWs?.readyState === WebSocket.OPEN) {
    audioWs.send(data);
  }
}

export function sendTextMessage(text: string, lang: string = 'en'): void {
  if (audioWs?.readyState === WebSocket.OPEN) {
    audioWs.send(JSON.stringify({ type: 'text', text, lang }));
  }
}
