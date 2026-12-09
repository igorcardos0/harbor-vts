export type Severity = "high" | "medium" | "info";

interface SeverityStyle {
  label: string;
  symbol: string;
  cls: string;
}

const STYLES: Record<Severity, SeverityStyle> = {
  high: { label: "HIGH", symbol: "▲", cls: "border-danger/60 bg-danger/15 text-danger" },
  medium: { label: "MEDIUM", symbol: "◆", cls: "border-warn/60 bg-warn/10 text-warn" },
  info: { label: "INFO", symbol: "●", cls: "border-info/50 bg-info/10 text-info" },
};

/** Severity as data: used by the badge and by the toasts. Unknown values fall back to info. */
export function severityStyle(severity: string): SeverityStyle {
  return STYLES[severity as Severity] ?? STYLES.info;
}

/** Severity is shown with a symbol and a word as well as a colour (never colour alone). */
export function SeverityBadge({ severity }: { severity: string }) {
  const s = severityStyle(severity);
  return (
    <span
      className={`inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[10px] font-semibold tracking-wide ${s.cls}`}
    >
      <span aria-hidden="true">{s.symbol}</span>
      {s.label}
    </span>
  );
}
