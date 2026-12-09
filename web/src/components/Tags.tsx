import { t, tMaybe } from "@/lib/i18n";

export function TierTag({ tier, label }: { tier: string; label?: string }) {
  const text = label ?? tMaybe(`tier.${tier}`, tier);
  const help = tMaybe(`tier.${tier}_help`, "");
  return (
    <span className={`tag tag--tier-${tier}`} title={help || undefined}>
      {text}
    </span>
  );
}

export function StrengthTag({ value }: { value: string }) {
  return (
    <span className={`tag${value === "strong" ? " tag--solid" : ""}`}>
      {t("collection.strengthLabel")} {tMaybe(`strength.${value}`, value)}
    </span>
  );
}

export function StatusTag({ value }: { value: string }) {
  return <span className="tag">{tMaybe(`status.${value}`, value)}</span>;
}
