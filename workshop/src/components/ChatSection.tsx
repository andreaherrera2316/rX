import { useState } from "react";
import { chat, type ChatResponse } from "../lib/api";
import { Send } from "lucide-react";

export function ChatSection() {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ChatResponse | null>(null);

  async function handleSend() {
    const msg = text.trim();
    if (!msg || busy) return;
    setBusy(true);
    setResult(null);
    try {
      setResult(await chat(msg));
    } catch {
      setResult({ reply: "Error al conectar con Max", speaker: null });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="p-6 rounded-2xl bg-[#0a0a0a] border border-[#1a1a1a]">
      <h2 className="text-xl font-semibold mb-4">Hablar con Max</h2>
      <p className="text-[#888] mb-4 text-sm">
        Escribe algo — Max responde y habla por la bocina
      </p>

      <div className="flex gap-2">
        <input
          type="text"
          placeholder="Escribe un mensaje..."
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleSend()}
          disabled={busy}
          className="flex-1 px-4 py-3 rounded-lg bg-black border border-[#222] text-white
                     placeholder-[#555] focus:outline-none focus:border-blue-500 text-lg"
        />
        <button
          onClick={handleSend}
          disabled={busy || !text.trim()}
          className="px-5 py-3 rounded-lg bg-blue-600 hover:bg-blue-500 text-white
                     transition-colors disabled:opacity-30 disabled:hover:bg-blue-600"
        >
          <Send size={20} />
        </button>
      </div>

      {busy && (
        <p className="text-blue-400 animate-pulse mt-3 text-sm">
          Max está pensando...
        </p>
      )}

      {result && (
        <div className="mt-4 p-4 rounded-xl border border-[#222] bg-[#050505]">
          <p className="text-sm">
            Max: <span className="text-blue-300">{result.reply}</span>
          </p>
        </div>
      )}
    </section>
  );
}
