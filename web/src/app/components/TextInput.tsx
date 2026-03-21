// components/TextInput.tsx — Type a message to Max
'use client';

import { useState } from 'react';

export default function TextInput({
  onSend,
}: {
  onSend: (text: string) => void;
}) {
  const [text, setText] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = text.trim();
    if (!trimmed) return;
    onSend(trimmed);
    setText('');
  };

  return (
    <form onSubmit={handleSubmit} className="flex gap-2">
      <input
        type="text"
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="Type a message..."
        className="flex-1 bg-neutral-800 border border-neutral-700 rounded-full px-4 py-2 text-sm text-neutral-100 placeholder-neutral-500 outline-none focus:border-neutral-500"
      />
      <button
        type="submit"
        className="bg-neutral-700 hover:bg-neutral-600 text-neutral-200 rounded-full px-4 py-2 text-sm transition-colors"
      >
        Send
      </button>
    </form>
  );
}
