import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { StartScreen } from "@/screens/StartScreen";

export const metadata: Metadata = { title: t("start.title") };

export default function Page() {
  return <StartScreen />;
}
