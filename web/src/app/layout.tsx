import type { Metadata, Viewport } from "next";
import type { ReactNode } from "react";
import "pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css";
import "@fontsource-variable/manrope/wght.css";
import "@fontsource/ibm-plex-mono/400.css";
import "@fontsource/ibm-plex-mono/500.css";
import "@/styles/tokens.css";
import "@/styles/base.css";
import "@/styles/components.css";
import "@/styles/screens.css";
import "@/styles/alts.css";
import "@/styles/motion.css";
import { AppDataProvider } from "@/components/AppData";
import { ToastProvider } from "@/components/Toast";
import { t } from "@/lib/i18n";

export const metadata: Metadata = {
  title: { default: t("meta.title"), template: `%s · ${t("meta.title")}` },
  description: t("meta.description"),
};

export const viewport: Viewport = {
  themeColor: "#f7f6f2",
  width: "device-width",
  initialScale: 1,
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko">
      <body>
        <AppDataProvider>
          <ToastProvider>{children}</ToastProvider>
        </AppDataProvider>
      </body>
    </html>
  );
}
