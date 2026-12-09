import type { Metadata } from "next";
import "@/styles/preview-fonts.css";
import { t } from "@/lib/i18n";
import { GuideScreen } from "@/screens/GuideScreen";

export const metadata: Metadata = { title: t("guide.title") };

// alt: 화면 대안 비교용 (베르니가 고르면 지운다)
export default async function Page({
  params,
  searchParams,
}: {
  params: Promise<{ versionId: string }>;
  searchParams: Promise<{ alt?: string }>;
}) {
  const { versionId } = await params;
  const { alt } = await searchParams;
  const layout =
    alt === "tabs" || alt === "spread" || alt === "request" ? alt : "long";
  return <GuideScreen versionId={versionId} layout={layout} />;
}
