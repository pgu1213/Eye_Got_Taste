import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { StartScreen } from "@/screens/StartScreen";

export const metadata: Metadata = { title: t("start.title") };

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ path?: string; focus?: string }>;
}) {
  const { path, focus } = await searchParams;
  const initialPath = path === "deepen" || path === "transfer" ? path : "new";
  return <StartScreen initialPath={initialPath} initialFocus={focus ?? null} />;
}
