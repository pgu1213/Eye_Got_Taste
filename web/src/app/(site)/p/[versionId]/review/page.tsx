import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { ReviewScreen } from "@/screens/ReviewScreen";

export const metadata: Metadata = { title: t("review.title") };

export default async function Page({
  params,
}: {
  params: Promise<{ versionId: string }>;
}) {
  const { versionId } = await params;
  return <ReviewScreen versionId={versionId} />;
}
