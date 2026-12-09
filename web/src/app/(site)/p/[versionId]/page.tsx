import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { CollectionScreen } from "@/screens/CollectionScreen";

export const metadata: Metadata = { title: t("collection.title") };

export default async function Page({ params }: { params: Promise<{ versionId: string }> }) {
  const { versionId } = await params;
  return <CollectionScreen versionId={versionId} />;
}
