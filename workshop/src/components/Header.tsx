import type { Profile } from "../lib/api";

interface Props {
  profiles: Profile[];
}

export function Header({ profiles }: Props) {
  return (
    <header className="text-center py-12 px-4">
      <h1 className="text-5xl font-bold tracking-tight mb-2">Max</h1>
      <p className="text-2xl text-blue-400 font-medium mb-6">¿Me Reconoces?</p>
      <p className="text-[#888] mb-6">
        Entrena a Max para que reconozca tu voz
      </p>

      {profiles.length > 0 && (
        <div className="flex flex-wrap justify-center gap-2">
          {profiles.map((p) => (
            <span
              key={p.id}
              className={`px-3 py-1 rounded-full text-sm border ${
                p.samples >= 5
                  ? "border-green-700 bg-green-950/40 text-green-300"
                  : "border-[#333] bg-[#111] text-[#888]"
              }`}
            >
              {p.name} · {p.samples}
            </span>
          ))}
        </div>
      )}

      {profiles.length === 0 && (
        <p className="text-[#444] text-sm">Nadie registrado todavía</p>
      )}
    </header>
  );
}
