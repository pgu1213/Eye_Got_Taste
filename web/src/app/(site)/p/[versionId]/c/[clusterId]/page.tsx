import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { ClusterScreen } from "@/screens/ClusterScreen";

export const metadata: Metadata = { title: t("cluster.title") };

export default async function Page({
  params,
}: {
  params: Promise<{ versionId: string; clusterId: string }>;
}) {
  const { versionId, clusterId } = await params;
  return <ClusterScreen versionId={versionId} clusterId={clusterId} />;
}
