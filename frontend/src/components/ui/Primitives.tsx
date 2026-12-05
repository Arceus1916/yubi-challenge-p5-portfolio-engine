import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, Info, Loader2 } from "lucide-react";

type BadgeTone = "sage" | "espresso" | "amber" | "neutral";

export function StatusBadge({
  label,
  tone = "neutral",
}: {
  label: string;
  tone?: BadgeTone;
}) {
  const classes: Record<BadgeTone, string> = {
    sage: "bg-sage-soft text-sage-deep border-sage-border",
    espresso: "bg-espresso-soft text-espresso-dark border-espresso-border",
    amber: "bg-amberwarn-soft text-amberwarn-deep border-amberwarn-border",
    neutral: "bg-espresso-soft text-espresso-mid border-espresso-border",
  };
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded border font-mono text-[11px] font-medium tracking-tight ${classes[tone]}`}
    >
      {label}
    </span>
  );
}

export function toneForStatus(status: string): BadgeTone {
  const s = status.toUpperCase();
  if (
    ["COMPLETED", "APPROVED", "EXECUTED", "PASS", "ACTIVE", "VALIDATED", "SUCCESS"].includes(s)
  ) {
    return "sage";
  }
  if (
    [
      "REJECTED",
      "COMPLIANCE_REJECTED",
      "RISK_REJECTED",
      "FAILED",
      "TIMEOUT",
      "EXPIRED",
      "PAUSED",
      "STOPPED",
      "RESTRICTED",
      "EXCLUDED",
      "RECOVERABLE",
      "WARN",
    ].includes(s)
  ) {
    return "amber";
  }
  return "espresso";
}

export function Card({
  title,
  subtitle,
  right,
  children,
  className = "",
}: {
  title?: string;
  subtitle?: string;
  right?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section
      className={`bg-panel border border-espresso/15 rounded-lg p-5 ${className}`}
    >
      {(title || right) && (
        <header className="flex flex-wrap items-start justify-between gap-3 mb-4">
          <div>
            {title && (
              <h2 className="font-headline text-base font-bold text-espresso">{title}</h2>
            )}
            {subtitle && <p className="text-xs text-espresso-mid mt-0.5">{subtitle}</p>}
          </div>
          {right && <div className="flex items-center gap-2">{right}</div>}
        </header>
      )}
      {children}
    </section>
  );
}

export function KpiCard({
  label,
  value,
  sublabel,
  icon,
  tone = "espresso",
}: {
  label: string;
  value: string;
  sublabel?: string;
  icon: ReactNode;
  tone?: "sage" | "espresso" | "amber";
}) {
  const valueTone =
    tone === "sage"
      ? "text-sage-deep"
      : tone === "amber"
        ? "text-amberwarn-deep"
        : "text-espresso";

  return (
    <div className="bg-panel border border-espresso/15 rounded-lg p-4 flex flex-col justify-between">
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-espresso-mid">{label}</span>
        <span className="text-espresso-mid">{icon}</span>
      </div>
      <div className="mt-3 flex items-baseline justify-between gap-2">
        <span className={`font-mono text-2xl font-semibold tabular-nums ${valueTone}`}>
          {value}
        </span>
        {sublabel && (
          <span className="font-mono text-[11px] text-espresso-mid tabular-nums truncate">
            {sublabel}
          </span>
        )}
      </div>
    </div>
  );
}

export function LoadingState({ label = "Loading institutional data..." }: { label?: string }) {
  return (
    <div className="flex items-center justify-center py-14 text-espresso-mid gap-2.5 text-sm">
      <Loader2 className="w-4 h-4 animate-spin text-sage-deep" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBanner({ message }: { message: string }) {
  return (
    <div className="flex items-start gap-2.5 rounded-lg border border-amberwarn-border bg-amberwarn-soft px-4 py-3 text-xs text-amberwarn-deep">
      <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
      <span>{message}</span>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-12 px-6 border border-dashed border-espresso/20 rounded-lg bg-canvas">
      <Info className="w-5 h-5 text-espresso-mid mb-2" />
      <div className="font-headline text-sm font-bold text-espresso">{title}</div>
      <p className="text-xs text-espresso-mid max-w-md mt-1">{description}</p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ComplianceVerifiedBanner({
  confirmedBreaches,
  executedOrders,
  preventedRejections,
}: {
  confirmedBreaches: number;
  executedOrders: number;
  preventedRejections: number;
}) {
  const safe = confirmedBreaches === 0;
  return (
    <div
      className={`rounded-lg border px-4 py-3 flex flex-wrap items-center justify-between gap-3 ${
        safe
          ? "bg-panel border-sage-border surface-accent"
          : "bg-amberwarn-soft border-amberwarn-border"
      }`}
    >
      <div className="flex items-center gap-3">
        {safe ? (
          <CheckCircle2 className="w-5 h-5 text-sage-deep shrink-0" />
        ) : (
          <AlertTriangle className="w-5 h-5 text-amberwarn-deep shrink-0" />
        )}
        <div>
          <div className="font-headline text-sm font-bold text-espresso">
            {safe
              ? "Zero Unsuitable Executed Trades Verified"
              : `Compliance Attention: ${confirmedBreaches} Unverified Transaction(s)`}
          </div>
          <div className="text-xs text-espresso-mid font-mono tabular-nums">
            Confirmed Breaches: {confirmedBreaches} / {executedOrders.toLocaleString()} Orders | Stage 1 & Stage 2 Deterministic Gate Active
          </div>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <StatusBadge
          label={`PREVENTED: ${preventedRejections}`}
          tone={preventedRejections > 0 ? "amber" : "neutral"}
        />
        <StatusBadge label={`BREACHES: ${confirmedBreaches}`} tone={safe ? "sage" : "amber"} />
      </div>
    </div>
  );
}
