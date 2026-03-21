// components/ConversationFeed.tsx — Scrolling transcript
'use client';

import { useEffect, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import type { Message } from '@/hooks/useConversation';

function MessageBubble({ message }: { message: Message }) {
  const isMax = message.role === 'Max';

  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      className={`flex flex-col gap-1 ${isMax ? 'items-start' : 'items-end'}`}
    >
      <span className="text-xs text-neutral-500 px-1">
        {message.role}
      </span>
      <div
        className={`px-3 py-2 rounded-2xl max-w-[85%] text-sm ${
          isMax
            ? 'bg-neutral-800 text-neutral-100'
            : 'bg-blue-600/20 text-blue-100'
        }`}
      >
        {message.text}
      </div>
    </motion.div>
  );
}

export default function ConversationFeed({
  messages,
  currentReply,
}: {
  messages: Message[];
  currentReply: string;
}) {
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages, currentReply]);

  return (
    <div className="flex-1 overflow-y-auto px-4 py-2 space-y-3">
      <AnimatePresence>
        {messages.map((msg) => (
          <MessageBubble key={msg.id} message={msg} />
        ))}
      </AnimatePresence>

      {currentReply && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          className="flex flex-col gap-1 items-start"
        >
          <span className="text-xs text-neutral-500 px-1">Max</span>
          <div className="px-3 py-2 rounded-2xl bg-neutral-800 text-neutral-100 text-sm">
            {currentReply}
            <motion.span
              animate={{ opacity: [1, 0] }}
              transition={{ duration: 0.5, repeat: Infinity }}
            >
              |
            </motion.span>
          </div>
        </motion.div>
      )}

      <div ref={bottomRef} />
    </div>
  );
}
