import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { HowToScreen } from "@/screens/HowToScreen";

export const metadata: Metadata = { title: t("howto.title") };

export default function Page() {
  return <HowToScreen />;
}
