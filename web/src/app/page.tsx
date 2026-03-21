// app/page.tsx — Main UI page
// Dumb: hooks provide all state, components render it.
'use client';

import { useState, useCallback } from 'react';
import { useConnection } from '@/hooks/useConnection';
import { useMaxState } from '@/hooks/useMaxState';
import { useConversation } from '@/hooks/useConversation';
import { useAudio } from '@/hooks/useAudio';
import { useMaxEvent } from '@/hooks/useMaxEvents';
import { sendTextMessage } from '@/infrastructure/WebSocketClient';

import StateIndicator from './components/StateIndicator';
import ConnectionBadge from './components/ConnectionBadge';
import ConversationFeed from './components/ConversationFeed';
import MicButton from './components/MicButton';
import TextInput from './components/TextInput';
import WaveformBar from './components/WaveformBar';

export default function Home() {
  const { connected } = useConnection();
  const state = useMaxState();
  const { messages, currentReply } = useConversation();
  const { micActive, toggleMic } = useAudio();
  const [audioLevel, setAudioLevel] = useState(0);

  useMaxEvent('audio_level', useCallback((data: { vol_pct: number }) => {
    setAudioLevel(data.vol_pct);
  }, []));

  const handleSendText = useCallback((text: string) => {
    sendTextMessage(text);
  }, []);

  return (
    <div className="flex flex-col h-dvh">
      {/* Header */}
      <header className="flex items-center justify-between px-4 py-3 border-b border-neutral-800">
        <div className="flex items-center gap-4">
          <h1 className="text-lg font-semibold">Max</h1>
          <StateIndicator state={state} />
        </div>
        <div className="flex items-center gap-3">
          <WaveformBar level={audioLevel} />
          <ConnectionBadge connected={connected} />
        </div>
      </header>

      {/* Conversation */}
      <ConversationFeed messages={messages} currentReply={currentReply} />

      {/* Input area */}
      <footer className="px-4 py-3 border-t border-neutral-800 space-y-3">
        <TextInput onSend={handleSendText} />
        <div className="flex justify-center">
          <MicButton active={micActive} onToggle={toggleMic} />
        </div>
      </footer>
    </div>
  );
}
