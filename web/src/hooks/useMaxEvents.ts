// hooks/useMaxEvents.ts — Subscribe to EventNotifier from React
import { useEffect } from 'react';
import { eventNotifier, type Listener } from '@/infrastructure/EventNotifier';

export function useMaxEvent<T>(event: string, handler: Listener<T>): void {
  useEffect(() => {
    return eventNotifier.on(event, handler);
  }, [event, handler]);
}
