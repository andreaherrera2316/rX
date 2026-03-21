// infrastructure/AudioManager.ts — Mic capture + TTS playback
//
// Pure TypeScript, no React. Uses AudioWorklet for low-latency mic capture
// and AudioContext for TTS playback.

import { sendAudioChunk } from './WebSocketClient';
import { eventNotifier } from './EventNotifier';

const MIC_SAMPLE_RATE = 16000;
const TTS_SAMPLE_RATE = 22050;

// ── Mic capture ─────────────────────────────────────────────────────────────

let micStream: MediaStream | null = null;
let micContext: AudioContext | null = null;
let micProcessor: ScriptProcessorNode | null = null;
let micActive = false;

export async function startMic(): Promise<void> {
  if (micActive) return;

  try {
    micStream = await navigator.mediaDevices.getUserMedia({
      audio: {
        sampleRate: MIC_SAMPLE_RATE,
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
      },
    });

    micContext = new AudioContext({ sampleRate: MIC_SAMPLE_RATE });
    const source = micContext.createMediaStreamSource(micStream);

    // ScriptProcessorNode for PCM capture (AudioWorklet would be ideal
    // but requires serving a separate worklet file)
    const bufferSize = 4096;
    micProcessor = micContext.createScriptProcessor(bufferSize, 1, 1);

    micProcessor.onaudioprocess = (e) => {
      const float32 = e.inputBuffer.getChannelData(0);
      // Convert float32 → int16
      const int16 = new Int16Array(float32.length);
      for (let i = 0; i < float32.length; i++) {
        const s = Math.max(-1, Math.min(1, float32[i]));
        int16[i] = s < 0 ? s * 0x8000 : s * 0x7FFF;
      }
      sendAudioChunk(int16.buffer);
    };

    source.connect(micProcessor);
    micProcessor.connect(micContext.destination);

    micActive = true;
    eventNotifier.emit('mic', { active: true });
    console.log('[audio] mic started');
  } catch (err) {
    console.error('[audio] mic error:', err);
  }
}

export function stopMic(): void {
  if (!micActive) return;

  micProcessor?.disconnect();
  micProcessor = null;
  micStream?.getTracks().forEach((t) => t.stop());
  micStream = null;
  micContext?.close();
  micContext = null;

  micActive = false;
  eventNotifier.emit('mic', { active: false });
  console.log('[audio] mic stopped');
}

export function isMicActive(): boolean {
  return micActive;
}

// ── TTS playback ────────────────────────────────────────────────────────────

let playbackContext: AudioContext | null = null;
let nextPlayTime = 0;

function getPlaybackContext(): AudioContext {
  if (!playbackContext) {
    playbackContext = new AudioContext({ sampleRate: TTS_SAMPLE_RATE });
  }
  return playbackContext;
}

export function playTtsAudio(data: ArrayBuffer): void {
  const ctx = getPlaybackContext();
  const int16 = new Int16Array(data);
  const float32 = new Float32Array(int16.length);

  // int16 → float32
  for (let i = 0; i < int16.length; i++) {
    float32[i] = int16[i] / 32768;
  }

  const buffer = ctx.createBuffer(1, float32.length, TTS_SAMPLE_RATE);
  buffer.getChannelData(0).set(float32);

  const source = ctx.createBufferSource();
  source.buffer = buffer;
  source.connect(ctx.destination);

  // Schedule seamless playback
  const now = ctx.currentTime;
  if (nextPlayTime < now) {
    nextPlayTime = now;
  }
  source.start(nextPlayTime);
  nextPlayTime += buffer.duration;
}

export function stopTtsPlayback(): void {
  playbackContext?.close();
  playbackContext = null;
  nextPlayTime = 0;
}
