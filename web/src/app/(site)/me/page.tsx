import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { MeScreen } from "@/screens/MeScreen";

export const metadata: Metadata = { title: t("me.title") };

export default function Page() {
  return <MeScreen />;
}
