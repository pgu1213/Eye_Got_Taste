import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { CompareScreen } from "@/screens/CompareScreen";

export const metadata: Metadata = { title: t("compare.title") };

export default async function Page({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  return <CompareScreen sessionId={id} />;
}
