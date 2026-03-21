// hooks/useMaxState.ts — Current brain state
import { useState, useCallback } from 'react';
import { useMaxEvent } from './useMaxEvents';

export type MaxState = 'LISTENING' | 'CAPTURING' | 'PROCESSING' | 'SPEAKING' | 'UNKNOWN';

export function useMaxState(): MaxState {
  const [state, setState] = useState<MaxState>('UNKNOWN');

  const handler = useCallback((data: { state: string }) => {
    setState(data.state as MaxState);
  }, []);

  useMaxEvent('state', handler);
  return state;
}
