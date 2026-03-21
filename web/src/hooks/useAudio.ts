// hooks/useAudio.ts — Mic toggle and audio state
import { useState, useCallback } from 'react';
import { startMic, stopMic, isMicActive } from '@/infrastructure/AudioManager';
import { useMaxEvent } from './useMaxEvents';

export function useAudio(): {
  micActive: boolean;
  toggleMic: () => void;
} {
  const [micActive, setMicActive] = useState(false);

  useMaxEvent('mic', useCallback((data: { active: boolean }) => {
    setMicActive(data.active);
  }, []));

  const toggleMic = useCallback(() => {
    if (isMicActive()) {
      stopMic();
    } else {
      startMic();
    }
  }, []);

  return { micActive, toggleMic };
}
