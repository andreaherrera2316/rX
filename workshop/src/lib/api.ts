const BASE = import.meta.env.VITE_API_URL ?? "";

export interface Profile {
  id: string;
  name: string;
  samples: number;
}

export interface HealthResponse {
  status: string;
  state: string;
  profiles: number;
  ts: number;
}

export interface EnrollResponse {
  profile_id: string;
  name: string;
  samples: number;
  status: string;
  tip: string;
}

export interface VoiceResponse {
  transcription: string;
  reply: string;
  speaker: string | null;
  confidence: number;
  recognized: boolean;
}

export async function getHealth(): Promise<HealthResponse> {
  const res = await fetch(`${BASE}/api/health`);
  return res.json();
}

export async function getProfiles(): Promise<Profile[]> {
  const res = await fetch(`${BASE}/api/profiles`);
  return res.json();
}

export async function enrollVoice(
  name: string,
  audio: Blob
): Promise<EnrollResponse> {
  const fd = new FormData();
  fd.append("name", name);
  fd.append("audio", audio, "recording.wav");
  const res = await fetch(`${BASE}/api/enroll`, { method: "POST", body: fd });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export async function challengeVoice(audio: Blob): Promise<VoiceResponse> {
  const fd = new FormData();
  fd.append("audio", audio, "recording.wav");
  const res = await fetch(`${BASE}/api/voice`, { method: "POST", body: fd });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

export interface ChatResponse {
  reply: string;
  speaker: string | null;
}

export async function chat(message: string, lang = "es"): Promise<ChatResponse> {
  const res = await fetch(`${BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, lang }),
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}
