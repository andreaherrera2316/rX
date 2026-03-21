import { useState, useRef } from "react";
import { MicButton } from "./MicButton";
import { useRecorder } from "../hooks/useRecorder";
import { enrollVoice } from "../lib/api";
import { Upload } from "lucide-react";

interface Props {
  onEnrolled: () => void;
}

export function EnrollSection({ onEnrolled }: Props) {
  const [name, setName] = useState("");
  const [samples, setSamples] = useState(0);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const { recording, error, start, stop } = useRecorder();
  const fileRef = useRef<HTMLInputElement>(null);

  async function submit(blob: Blob) {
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
  }

  async function handleTap() {
    if (!name.trim()) { setMsg("Escribe tu nombre primero"); return; }
    if (recording) {
      const blob = await stop();
      if (blob) await submit(blob);
    } else {
      setMsg("");
      await start();
    }
  }

  function handleFile(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!name.trim()) { setMsg("Escribe tu nombre primero"); return; }
    submit(file);
    e.target.value = "";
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

      <div className="flex items-center gap-3">
        <MicButton
          recording={recording}
          onTap={handleTap}
          disabled={busy || !name.trim()}
        />

        <button
          onClick={() => fileRef.current?.click()}
          disabled={busy || !name.trim()}
          className="flex items-center gap-2 px-4 py-3 rounded-lg bg-[#111] border border-[#222]
                     text-[#888] hover:text-white hover:border-blue-500 transition-colors
                     disabled:opacity-30 text-sm"
        >
          <Upload size={16} />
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

        <div className="flex-1 text-left">
          {recording && (
            <p className="text-red-400 animate-pulse text-sm">Grabando...</p>
          )}
          {!recording && msg && (
            <p className={`text-sm ${samples >= 5 ? "text-green-400" : "text-[#888]"}`}>{msg}</p>
          )}
          {error && <p className="text-red-400 text-sm">{error}</p>}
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
