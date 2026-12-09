import type { Metadata } from "next";
import "@/styles/preview-fonts.css";
import { t } from "@/lib/i18n";
import { GuideScreen } from "@/screens/GuideScreen";

export const metadata: Metadata = { title: t("guide.title") };

export default async function Page({ params }: { params: Promise<{ versionId: string }> }) {
  const { versionId } = await params;
  return <GuideScreen versionId={versionId} />;
}
