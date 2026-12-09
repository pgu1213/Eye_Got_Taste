import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { RateScreen } from "@/screens/RateScreen";

export const metadata: Metadata = { title: t("rate.title") };

// alt: 화면 대안 비교용 (베르니가 고르면 지운다)
export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ alt?: string }>;
}) {
  const { id } = await params;
  const { alt } = await searchParams;
  const layout =
    alt === "stage" ? "stage" : alt === "ledger" ? "ledger" : "panel";
  return <RateScreen sessionId={id} layout={layout} />;
}
