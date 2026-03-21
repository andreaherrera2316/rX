// hooks/useConnection.ts — WebSocket connection status
import { useState, useCallback, useEffect } from 'react';
import { connectEvents, connectAudio, disconnectEvents, disconnectAudio } from '@/infrastructure/WebSocketClient';
import { playTtsAudio } from '@/infrastructure/AudioManager';
import { useMaxEvent } from './useMaxEvents';

export function useConnection(): {
  connected: boolean;
} {
  const [connected, setConnected] = useState(false);

  useMaxEvent('connection', useCallback((data: { connected: boolean }) => {
    setConnected(data.connected);
  }, []));

  useEffect(() => {
    connectEvents();
    connectAudio(playTtsAudio);

    return () => {
      disconnectEvents();
      disconnectAudio();
    };
  }, []);

  return { connected };
}
