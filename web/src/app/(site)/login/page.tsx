import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { AuthScreen } from "@/screens/AuthScreen";

export const metadata: Metadata = { title: t("auth.loginTitle") };

export default function Page() {
  return <AuthScreen mode="login" />;
}
