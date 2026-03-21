// components/StateIndicator.tsx — Pulsing state dot
'use client';

import { motion } from 'framer-motion';
import type { MaxState } from '@/hooks/useMaxState';

const STATE_COLORS: Record<string, string> = {
  LISTENING: '#4ade80',    // green
  CAPTURING: '#facc15',    // yellow
  PROCESSING: '#60a5fa',   // blue
  SPEAKING: '#c084fc',     // purple
  UNKNOWN: '#6b7280',      // gray
};

const STATE_LABELS: Record<string, string> = {
  LISTENING: 'Listening',
  CAPTURING: 'Hearing you',
  PROCESSING: 'Thinking',
  SPEAKING: 'Speaking',
  UNKNOWN: 'Connecting',
};

export default function StateIndicator({ state }: { state: MaxState }) {
  const color = STATE_COLORS[state] || STATE_COLORS.UNKNOWN;
  const label = STATE_LABELS[state] || state;
  const isPulsing = state === 'CAPTURING' || state === 'SPEAKING';

  return (
    <div className="flex items-center gap-3">
      <motion.div
        className="w-3 h-3 rounded-full"
        style={{ backgroundColor: color }}
        animate={isPulsing ? {
          scale: [1, 1.4, 1],
          opacity: [1, 0.6, 1],
        } : {}}
        transition={isPulsing ? {
          duration: 1,
          repeat: Infinity,
          ease: 'easeInOut',
        } : {}}
      />
      <span className="text-sm text-neutral-400">{label}</span>
    </div>
  );
}
