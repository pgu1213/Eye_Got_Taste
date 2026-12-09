import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { CollectionScreen } from "@/screens/CollectionScreen";

export const metadata: Metadata = { title: t("collection.title") };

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
    alt === "index" ? "index" : alt === "field" ? "field" : "plates";
  return <CollectionScreen versionId={versionId} layout={layout} />;
}
