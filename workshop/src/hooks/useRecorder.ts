import { useRef, useState, useCallback } from "react";
import { encodeWav } from "../lib/wav";

const SAMPLE_RATE = 16000;

export function useRecorder() {
  const [recording, setRecording] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ctxRef = useRef<AudioContext | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const procRef = useRef<ScriptProcessorNode | null>(null);
  const chunksRef = useRef<Float32Array[]>([]);

  const start = useCallback(async () => {
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { sampleRate: SAMPLE_RATE, channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      const ctx = new AudioContext({ sampleRate: SAMPLE_RATE });
      if (ctx.state === "suspended") await ctx.resume();

      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);

      chunksRef.current = [];
      proc.onaudioprocess = (e) => {
        chunksRef.current.push(new Float32Array(e.inputBuffer.getChannelData(0)));
      };

      source.connect(proc);
      proc.connect(ctx.destination);

      ctxRef.current = ctx;
      streamRef.current = stream;
      procRef.current = proc;
      setRecording(true);
    } catch (err) {
      setError("No se pudo acceder al micrófono");
      console.error(err);
    }
  }, []);

  const stop = useCallback(async (): Promise<Blob | null> => {
    const ctx = ctxRef.current;
    const stream = streamRef.current;
    const proc = procRef.current;

    if (proc) { proc.disconnect(); procRef.current = null; }
    if (stream) { stream.getTracks().forEach((t) => t.stop()); streamRef.current = null; }
    if (ctx) { await ctx.close(); ctxRef.current = null; }

    setRecording(false);

    const chunks = chunksRef.current;
    if (chunks.length === 0) return null;

    const total = chunks.reduce((n, c) => n + c.length, 0);
    if (total < SAMPLE_RATE) {
      setError("Graba al menos 1 segundo");
      return null;
    }

    const samples = new Float32Array(total);
    let offset = 0;
    for (const c of chunks) { samples.set(c, offset); offset += c.length; }

    return encodeWav(samples, SAMPLE_RATE);
  }, []);

  return { recording, error, start, stop };
}
