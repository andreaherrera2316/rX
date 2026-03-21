// components/WaveformBar.tsx — Audio level visualization
'use client';

import { motion } from 'framer-motion';

export default function WaveformBar({ level }: { level: number }) {
  // level: 0-100
  const barCount = 5;
  const normalized = Math.min(100, Math.max(0, level)) / 100;

  return (
    <div className="flex items-end gap-[2px] h-4">
      {Array.from({ length: barCount }, (_, i) => {
        const threshold = (i + 1) / barCount;
        const active = normalized >= threshold * 0.5;
        const height = 4 + (i * 3);

        return (
          <motion.div
            key={i}
            className="w-[3px] rounded-full"
            style={{
              height: `${height}px`,
              backgroundColor: active ? '#4ade80' : '#333',
            }}
            animate={active ? { scaleY: [1, 1.3, 1] } : {}}
            transition={{ duration: 0.3, repeat: active ? Infinity : 0 }}
          />
        );
      })}
    </div>
  );
}
