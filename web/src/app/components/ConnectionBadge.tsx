// components/ConnectionBadge.tsx — WebSocket connection status
'use client';

export default function ConnectionBadge({ connected }: { connected: boolean }) {
  return (
    <div className="flex items-center gap-2">
      <div
        className={`w-2 h-2 rounded-full ${connected ? 'bg-green-500' : 'bg-red-500'}`}
      />
      <span className="text-xs text-neutral-500">
        {connected ? 'Connected' : 'Disconnected'}
      </span>
    </div>
  );
}
