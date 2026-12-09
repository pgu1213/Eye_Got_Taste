import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { RateScreen } from "@/screens/RateScreen";

export const metadata: Metadata = { title: t("rate.title") };

export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <RateScreen sessionId={id} />;
}
