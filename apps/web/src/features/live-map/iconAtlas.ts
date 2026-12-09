/** One small canvas holds both icons (an arrow for vessels under way, a dot for stopped ones). */
export interface IconAtlas {
  url: string;
  mapping: Record<string, { x: number; y: number; width: number; height: number; mask: boolean }>;
}

export function buildIconAtlas(): IconAtlas | null {
  const canvas = document.createElement("canvas");
  canvas.width = 128;
  canvas.height = 64;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null; // jsdom has no canvas
  ctx.fillStyle = "#fff";
  // arrow pointing up: rotation 0 = north
  ctx.beginPath();
  ctx.moveTo(32, 6);
  ctx.lineTo(50, 56);
  ctx.lineTo(32, 46);
  ctx.lineTo(14, 56);
  ctx.closePath();
  ctx.fill();
  // dot
  ctx.beginPath();
  ctx.arc(96, 32, 16, 0, Math.PI * 2);
  ctx.fill();
  return {
    url: canvas.toDataURL("image/png"),
    mapping: {
      arrow: { x: 0, y: 0, width: 64, height: 64, mask: true },
      dot: { x: 64, y: 0, width: 64, height: 64, mask: true },
    },
  };
}
