import { HomeScreen } from "@/screens/HomeScreen";
import { HomeCast, HomeSheet, HomeWall } from "@/screens/alts/ConceptHeroes";
import { HomeAnnotated, HomeContact, HomeContents } from "@/screens/alts/HomeAlts";

// alt: 화면 대안 비교용 (베르니가 고르면 지운다)
export default async function Page({ searchParams }: { searchParams: Promise<{ alt?: string }> }) {
  const { alt } = await searchParams;
  if (alt === "toc") return <HomeContents />;
  if (alt === "anno") return <HomeAnnotated />;
  if (alt === "contact") return <HomeContact />;
  if (alt === "cast") return <HomeCast />;
  if (alt === "wall") return <HomeWall />;
  if (alt === "sheet") return <HomeSheet />;
  return <HomeScreen />;
}
