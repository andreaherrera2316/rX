import { useState } from "react";
import { MicButton } from "./MicButton";
import { useRecorder } from "../hooks/useRecorder";
import { challengeVoice, type VoiceResponse } from "../lib/api";

export function ChallengeSection() {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<VoiceResponse | null>(null);
  const { recording, error, start, stop } = useRecorder();

  async function handleTap() {
    if (recording) {
      const blob = await stop();
      if (!blob) return;
      setBusy(true);
      setResult(null);
      try {
        const res = await challengeVoice(blob);
        setResult(res);
      } catch {
        setResult(null);
      } finally {
        setBusy(false);
      }
    } else {
      setResult(null);
      await start();
    }
  }

  return (
    <section className="p-6 rounded-2xl bg-[#0a0a0a] border border-[#1a1a1a]">
      <h2 className="text-xl font-semibold mb-4">Desafiar a Max</h2>
      <p className="text-[#888] mb-5 text-sm">
        Habla con Max — a ver si te reconoce
      </p>

      <div className="flex justify-center mb-5">
        <MicButton
          recording={recording}
          onTap={handleTap}
          size="lg"
          disabled={busy}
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
