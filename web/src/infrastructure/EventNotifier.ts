// infrastructure/EventNotifier.ts — Observer pattern (pub/sub)
//
// Pure TypeScript, no React dependency.
// Any part of the app can subscribe/emit without prop drilling.

export type Listener<T = unknown> = (data: T) => void;

class EventNotifier {
  private listeners = new Map<string, Set<Listener>>();

  on<T>(event: string, listener: Listener<T>): () => void {
    if (!this.listeners.has(event)) {
      this.listeners.set(event, new Set());
    }
    const set = this.listeners.get(event)!;
    set.add(listener as Listener);

    // Return unsubscribe function
    return () => {
      set.delete(listener as Listener);
      if (set.size === 0) this.listeners.delete(event);
    };
  }

  emit<T>(event: string, data: T): void {
    const set = this.listeners.get(event);
    if (!set) return;
    for (const listener of set) {
      try {
        listener(data);
      } catch (e) {
        console.error(`[EventNotifier] error in ${event} listener:`, e);
      }
    }
  }

  off(event: string): void {
    this.listeners.delete(event);
  }

  clear(): void {
    this.listeners.clear();
  }
}

// Singleton instance — shared across the app
export const eventNotifier = new EventNotifier();

// Event types emitted by the brain
export interface MaxEvents {
  state: { state: string };
  transcription: {
    pid: string;
    text: string;
    lang: string;
    speaker: string | null;
    confidence: number;
  };
  reply_started: Record<string, never>;
  reply_token: { token: string };
  reply_complete: { text: string; lang: string };
  tts_speaking: { text: string };
  tts_done: Record<string, never>;
  tts_interrupted: Record<string, never>;
  audio_level: { pid: string; vol_pct: number };
  peripheral_connected: { pid: string; ptype: string; fmt: string };
  peripheral_disconnected: { pid: string };
  // Client-side events
  connection: { connected: boolean };
  mic: { active: boolean };
}
