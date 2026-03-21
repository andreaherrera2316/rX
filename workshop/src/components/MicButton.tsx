import { Mic, Square } from "lucide-react";

interface Props {
  recording: boolean;
  onTap: () => void;
  size?: "sm" | "lg";
  disabled?: boolean;
}

export function MicButton({ recording, onTap, size = "sm", disabled }: Props) {
  const px = size === "lg" ? "w-20 h-20" : "w-14 h-14";
  const icon = size === "lg" ? 32 : 22;

  return (
    <button
      onClick={onTap}
      disabled={disabled}
      className={`relative rounded-full flex items-center justify-center transition-all
        ${recording ? "bg-red-600 scale-105" : "bg-blue-600 hover:bg-blue-500"}
        ${disabled ? "opacity-40 cursor-not-allowed" : "cursor-pointer"}
        ${px}`}
    >
      {recording && (
        <span className="absolute inset-0 rounded-full bg-red-500 mic-pulse" />
      )}
      <span className="relative z-10">
        {recording ? <Square size={icon} /> : <Mic size={icon} />}
      </span>
    </button>
  );
}
