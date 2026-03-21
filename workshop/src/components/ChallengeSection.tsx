import { useState, useRef } from "react";
import { MicButton } from "./MicButton";
import { useRecorder } from "../hooks/useRecorder";
import { challengeVoice, type VoiceResponse } from "../lib/api";
import { Upload } from "lucide-react";

export function ChallengeSection() {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<VoiceResponse | null>(null);
  const { recording, error, start, stop } = useRecorder();
  const fileRef = useRef<HTMLInputElement>(null);

  async function submit(blob: Blob) {
    setBusy(true);
    setResult(null);
    try {
      setResult(await challengeVoice(blob));
    } catch {
      setResult({ transcription: "", reply: "Error al conectar con Max", speaker: null, confidence: 0, recognized: false });
    } finally {
      setBusy(false);
    }
  }

  async function handleTap() {
    if (recording) {
      const blob = await stop();
      if (blob) await submit(blob);
    } else {
      setResult(null);
      await start();
    }
  }

  function handleFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (file) submit(file);
    e.target.value = "";
  }

  return (
    <section className="p-6 rounded-2xl bg-[#0a0a0a] border border-[#1a1a1a]">
      <h2 className="text-xl font-semibold mb-4">Desafiar a Max</h2>
      <p className="text-[#888] mb-5 text-sm">
        Habla con Max — a ver si te reconoce
      </p>

      <div className="flex justify-center gap-4 mb-5">
        <MicButton
          recording={recording}
          onTap={handleTap}
          size="lg"
          disabled={busy}
        />
        <button
          onClick={() => fileRef.current?.click()}
          disabled={busy}
          className="flex items-center gap-2 px-5 py-3 rounded-xl bg-[#111] border border-[#222]
                     text-[#888] hover:text-white hover:border-blue-500 transition-colors
                     disabled:opacity-30"
        >
          <Upload size={18} />
          Subir audio
        </button>
        <input
          ref={fileRef}
          type="file"
          accept="audio/*"
          capture="user"
          onChange={handleFile}
          className="hidden"
        />
      </div>

      {recording && (
        <p className="text-center text-red-400 animate-pulse">
          Escuchando...
        </p>
      )}
      {busy && (
        <p className="text-center text-blue-400 animate-pulse">
          Max está pensando...
        </p>
      )}
      {error && <p className="text-center text-red-400">{error}</p>}

      {result && (
        <div
          className={`mt-4 p-4 rounded-xl border ${
            result.recognized
              ? "border-green-600 bg-green-950/30"
              : "border-red-600 bg-red-950/30"
          }`}
        >
          <p className="text-lg font-bold mb-2">
            {result.recognized
              ? `¡Te reconoció! — ${result.speaker}`
              : "No te reconoció"}
          </p>

          {result.confidence > 0 && (
            <p className="text-sm text-[#888] mb-2">
              Confianza: {Math.round(result.confidence * 100)}%
            </p>
          )}

          {result.transcription && (
            <p className="text-sm text-[#666] mb-2">
              Dijiste: <span className="text-[#aaa]">"{result.transcription}"</span>
            </p>
          )}

          {result.reply && (
            <p className="text-sm mt-2">
              Max: <span className="text-blue-300">{result.reply}</span>
            </p>
          )}

          {!result.recognized && (
            <p className="text-xs text-[#666] mt-3">
              Registra tu voz primero con al menos 5 muestras
            </p>
          )}
        </div>
      )}
    </section>
  );
}
