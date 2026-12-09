import { HomeScreen } from "@/screens/HomeScreen";
import { HomeAnnotated, HomeContact, HomeContents } from "@/screens/alts/HomeAlts";
import { HomeSplit } from "@/screens/alts/HomeSplit";

// alt: 화면 대안 비교용 (베르니가 고르면 지운다)
export default async function Page({ searchParams }: { searchParams: Promise<{ alt?: string }> }) {
  const { alt } = await searchParams;
  if (alt === "split") return <HomeSplit />;
  if (alt === "toc") return <HomeContents />;
  if (alt === "anno") return <HomeAnnotated />;
  if (alt === "contact") return <HomeContact />;
  return <HomeScreen />;
}
