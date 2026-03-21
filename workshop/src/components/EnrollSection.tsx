import { useState } from "react";
import { MicButton } from "./MicButton";
import { useRecorder } from "../hooks/useRecorder";
import { enrollVoice } from "../lib/api";

interface Props {
  onEnrolled: () => void;
}

export function EnrollSection({ onEnrolled }: Props) {
  const [name, setName] = useState("");
  const [samples, setSamples] = useState(0);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const { recording, error, start, stop } = useRecorder();

  async function handleTap() {
    if (!name.trim()) { setMsg("Escribe tu nombre primero"); return; }

    if (recording) {
      const blob = await stop();
      if (!blob) return;
      setBusy(true);
      setMsg("Enviando...");
      try {
        const res = await enrollVoice(name.trim(), blob);
        setSamples(res.samples);
        setMsg(res.samples >= 5
          ? `¡${res.samples} muestras! Listo para el desafío`
          : `${res.samples}/5 muestras — graba más`);
        onEnrolled();
      } catch {
        setMsg("Error al enviar");
      } finally {
        setBusy(false);
      }
    } else {
      setMsg("");
      await start();
    }
  }

  return (
    <section className="p-6 rounded-2xl bg-[#0a0a0a] border border-[#1a1a1a]">
      <h2 className="text-xl font-semibold mb-4">Registrar Mi Voz</h2>

      <input
        type="text"
        placeholder="Tu nombre"
        value={name}
        onChange={(e) => setName(e.target.value)}
        disabled={recording || busy}
        className="w-full mb-4 px-4 py-3 rounded-lg bg-black border border-[#222] text-white
                   placeholder-[#555] focus:outline-none focus:border-blue-500 text-lg"
      />

      <div className="flex items-center gap-4">
        <MicButton
          recording={recording}
          onTap={handleTap}
          disabled={busy || !name.trim()}
        />
        <div className="flex-1 text-left">
          {recording && (
            <p className="text-red-400 animate-pulse">Grabando — habla ahora...</p>
          )}
          {!recording && msg && (
            <p className={samples >= 5 ? "text-green-400" : "text-[#888]"}>{msg}</p>
          )}
          {error && <p className="text-red-400">{error}</p>}
        </div>
      </div>

      {samples > 0 && (
        <div className="mt-3 flex gap-1">
          {Array.from({ length: 5 }).map((_, i) => (
            <div
              key={i}
              className={`h-2 flex-1 rounded-full transition-colors ${
                i < samples ? "bg-blue-500" : "bg-[#222]"
              }`}
            />
          ))}
        </div>
      )}
    </section>
  );
}
