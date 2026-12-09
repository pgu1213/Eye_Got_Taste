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
import "@/styles/concepts.css";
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

const CONCEPT_SCRIPT = `(function(){try{var k="egt-concept",q=new URLSearchParams(location.search).get("concept");if(q){if(q==="default")sessionStorage.removeItem(k);else sessionStorage.setItem(k,q)}var c=sessionStorage.getItem(k);if(c&&/^[a-z]+$/.test(c))document.documentElement.dataset.concept=c}catch(e){}})();`;

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko" suppressHydrationWarning>
      <head>
        {/* 디자인 컨셉 비교용: ?concept=plaster|gallery|proof 를 붙이면 그 탭에서 유지된다. default로 되돌린다 */}
        <script dangerouslySetInnerHTML={{ __html: CONCEPT_SCRIPT }} />
      </head>
      <body>
        <AppDataProvider>
          <ToastProvider>{children}</ToastProvider>
        </AppDataProvider>
      </body>
    </html>
  );
}
