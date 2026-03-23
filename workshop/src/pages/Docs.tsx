import { Link } from "react-router-dom";

const API_BASE = typeof window !== "undefined" ? window.location.origin : "https://maxine.taild65dbd.ts.net";

export function Docs() {
  return (
    <div className="min-h-dvh bg-black text-white px-4 py-8 max-w-2xl mx-auto">
      <Link to="/" className="text-blue-400 text-sm mb-6 block">← Volver</Link>

      <h1 className="text-3xl font-bold mb-2">API de Max</h1>
      <p className="text-[#888] mb-8">
        Base URL: <code className="bg-[#111] px-2 py-1 rounded text-blue-300">{API_BASE}</code>
      </p>

      <Endpoint
        method="GET"
        path="/api/health"
        desc="Estado del sistema"
        response={`{ "status": "ok", "state": "LISTENING", "profiles": 3 }`}
      />

      <Endpoint
        method="GET"
        path="/api/profiles"
        desc="Lista de voces registradas"
        response={`[{ "id": "andy", "name": "andy", "samples": 5 }]`}
      />

      <Endpoint
        method="POST"
        path="/api/enroll"
        desc="Registrar una muestra de voz"
        body={
          <div>
            <p className="text-sm text-[#888] mb-1">Content-Type: <code>multipart/form-data</code></p>
            <ul className="text-sm text-[#aaa] list-disc ml-4 space-y-1">
              <li><code>name</code> — nombre de la persona (texto)</li>
              <li><code>audio</code> — archivo WAV (cualquier sample rate)</li>
            </ul>
          </div>
        }
        response={`{ "profile_id": "andy", "name": "andy", "samples": 3, "status": "enrolled", "tip": "..." }`}
      />

      <Endpoint
        method="POST"
        path="/api/voice"
        desc="Desafío — ¿Max te reconoce?"
        body={
          <div>
            <p className="text-sm text-[#888] mb-1">Content-Type: <code>multipart/form-data</code></p>
            <ul className="text-sm text-[#aaa] list-disc ml-4 space-y-1">
              <li><code>audio</code> — archivo WAV con tu voz</li>
            </ul>
          </div>
        }
        response={`{
  "transcription": "hola max",
  "reply": "¡Hola Andy! Te reconocí por tu voz.",
  "speaker": "andy",
  "confidence": 0.87,
  "recognized": true
}`}
      />

      <Endpoint
        method="POST"
        path="/api/chat"
        desc="Chat de texto con Max"
        body={
          <div>
            <p className="text-sm text-[#888] mb-1">Content-Type: <code>application/json</code></p>
            <Code>{`{ "message": "Hola Max", "lang": "es" }`}</Code>
          </div>
        }
        response={`{ "reply": "¡Hola! ¿En qué te puedo ayudar?" }`}
      />

      <section className="mt-10 p-4 rounded-xl bg-[#0a0a0a] border border-[#1a1a1a]">
        <h3 className="font-semibold text-lg mb-2">Ejemplo con curl</h3>
        <Code>{`# Registrar voz
curl -X POST ${API_BASE}/api/enroll \\
  -F "name=tu_nombre" \\
  -F "audio=@grabacion.wav"

# Desafío
curl -X POST ${API_BASE}/api/voice \\
  -F "audio=@grabacion.wav"

# Chat
curl -X POST ${API_BASE}/api/chat \\
  -H "Content-Type: application/json" \\
  -d '{"message": "Hola Max", "lang": "es"}'`}</Code>
      </section>

      <section className="mt-10 p-4 rounded-xl bg-[#0a0a0a] border border-[#1a1a1a]">
        <h3 className="font-semibold text-lg mb-2">Ejemplo con JavaScript</h3>
        <Code>{`// Registrar voz (necesitas un Blob de audio WAV)
const fd = new FormData();
fd.append("name", "tu_nombre");
fd.append("audio", audioBlob, "recording.wav");

const res = await fetch("${API_BASE}/api/enroll", {
  method: "POST",
  body: fd,
});
const data = await res.json();
console.log(data.samples); // número de muestras

// Desafío
const fd2 = new FormData();
fd2.append("audio", audioBlob, "recording.wav");

const res2 = await fetch("${API_BASE}/api/voice", {
  method: "POST",
  body: fd2,
});
const result = await res2.json();
console.log(result.recognized); // true/false
console.log(result.speaker);    // "tu_nombre" o null`}</Code>
      </section>

      <p className="text-[#444] text-xs mt-8 mb-4 text-center">
        Audio: WAV, cualquier sample rate (el server convierte a 16kHz). Mínimo 1 segundo. 5+ muestras recomendadas.
      </p>
    </div>
  );
}

function Endpoint({
  method,
  path,
  desc,
  body,
  response,
}: {
  method: string;
  path: string;
  desc: string;
  body?: React.ReactNode;
  response: string;
}) {
  const color = method === "GET" ? "text-green-400" : "text-yellow-400";
  return (
    <section className="mb-6 p-4 rounded-xl bg-[#0a0a0a] border border-[#1a1a1a]">
      <div className="flex items-center gap-2 mb-1">
        <span className={`text-xs font-mono font-bold ${color}`}>{method}</span>
        <code className="text-sm text-white">{path}</code>
      </div>
      <p className="text-sm text-[#888] mb-3">{desc}</p>
      {body && <div className="mb-3">{body}</div>}
      <p className="text-xs text-[#666] mb-1">Respuesta:</p>
      <Code>{response}</Code>
    </section>
  );
}

function Code({ children }: { children: string }) {
  return (
    <pre className="bg-[#111] p-3 rounded-lg text-xs text-[#ccc] overflow-x-auto whitespace-pre-wrap">
      {children}
    </pre>
  );
}
