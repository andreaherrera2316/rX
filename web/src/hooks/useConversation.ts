// hooks/useConversation.ts — Conversation history from brain events
import { useState, useCallback } from 'react';
import { useMaxEvent } from './useMaxEvents';

export interface Message {
  id: number;
  role: string;        // speaker name, "unknown", or "Max"
  text: string;
  lang: string;
  timestamp: number;
}

let nextId = 0;

export function useConversation(): {
  messages: Message[];
  currentReply: string;
} {
  const [messages, setMessages] = useState<Message[]>([]);
  const [currentReply, setCurrentReply] = useState('');

  // User spoke (transcription)
  useMaxEvent('transcription', useCallback((data: {
    text: string; lang: string; speaker: string | null;
  }) => {
    setMessages((prev) => [
      ...prev.slice(-99),
      {
        id: nextId++,
        role: data.speaker || 'unknown',
        text: data.text,
        lang: data.lang,
        timestamp: Date.now(),
      },
    ]);
  }, []));

  // Max started replying
  useMaxEvent('reply_started', useCallback(() => {
    setCurrentReply('');
  }, []));

  // Streaming token
  useMaxEvent('reply_token', useCallback((data: { token: string }) => {
    setCurrentReply((prev) => prev + data.token);
  }, []));

  // Max finished replying
  useMaxEvent('reply_complete', useCallback((data: { text: string; lang: string }) => {
    setMessages((prev) => [
      ...prev.slice(-99),
      {
        id: nextId++,
        role: 'Max',
        text: data.text,
        lang: data.lang,
        timestamp: Date.now(),
      },
    ]);
    setCurrentReply('');
  }, []));

  // Interrupted
  useMaxEvent('tts_interrupted', useCallback(() => {
    setCurrentReply((prev) => {
      if (prev) {
        setMessages((msgs) => [
          ...msgs.slice(-99),
          {
            id: nextId++,
            role: 'Max',
            text: prev + '...',
            lang: 'en',
            timestamp: Date.now(),
          },
        ]);
      }
      return '';
    });
  }, []));

  return { messages, currentReply };
}
