"use client";

import { useAppData } from "@/components/AppData";
import { TierLegend } from "@/components/Shell";
import { StartCta } from "@/components/StartCta";
import { t } from "@/lib/i18n";

const SCALE = ["s-2", "s-1", "s0", "s1", "s2"] as const;
const SCALE_NUM: Record<(typeof SCALE)[number], string> = { s2: "+2", s1: "+1", s0: "0", "s-1": "-1", "s-2": "-2" };
const PATHS = ["new", "transfer", "deepen"] as const;

export function HowToScreen() {
  const { meta } = useAppData();
  const toc = [
    ["flow", t("howto.flowTitle")],
    ["paths", t("howto.pathsTitle")],
    ["tiers", t("howto.tiersTitle")],
    ["save", t("howto.saveTitle")],
    ["source", t("howto.sourceTitle")],
  ] as const;

  return (
    <div className="wrap howto">
      <header className="page-head howto__head">
        <h1>{t("howto.title")}</h1>
        <p className="lead">{t("howto.lead")}</p>
      </header>

      <nav className="howto__toc" aria-label={t("howto.tocLabel")}>
        <ol>
          {toc.map(([id, label]) => (
            <li key={id}>
              <a href={`#${id}`}>{label}</a>
            </li>
          ))}
        </ol>
      </nav>

      <div className="howto__body">
        <section id="flow" className="howto__sec" aria-labelledby="flow-title">
          <h2 id="flow-title">{t("howto.flowTitle")}</h2>
          <div className="howto__step">
            <h3>{t("howto.rateTitle")}</h3>
            <p>{t("home.step1Body")}</p>
            <p>{t("howto.rateScale")}</p>
            <ol className="howto__scale" aria-label={t("rate.scaleLegend")}>
              {SCALE.map((k) => (
                <li key={k}>
                  <span className="mono">{SCALE_NUM[k]}</span>
                  {t(`rate.${k}`)}
                </li>
              ))}
            </ol>
            {meta ? <p>{t("howto.rateMore", { finish: meta.finish_min_ratings, limit: meta.rating_limit })}</p> : null}
            <p className="muted">{t("howto.rateKeys")}</p>
          </div>
          <div className="howto__step">
            <h3>{t("howto.reviewTitle")}</h3>
            <p>{t("howto.reviewBody")}</p>
          </div>
          <div className="howto__step">
            <h3>{t("howto.collectionTitle")}</h3>
            <p>{t("home.step2Body")}</p>
          </div>
          <div className="howto__step">
            <h3>{t("howto.specTitle")}</h3>
            <p>{t("home.step3Body")}</p>
          </div>
        </section>

        <section id="paths" className="howto__sec" aria-labelledby="paths-title">
          <h2 id="paths-title">{t("howto.pathsTitle")}</h2>
          <p>{t("howto.pathsBody")}</p>
          <dl className="howto__defs">
            {PATHS.map((p) => (
              <div key={p}>
                <dt>{t(`entry.${p}`)}</dt>
                <dd>{t(`start.${p}Body`)}</dd>
              </div>
            ))}
          </dl>
        </section>

        <section id="tiers" className="howto__sec" aria-labelledby="tiers-title">
          <h2 id="tiers-title">{t("howto.tiersTitle")}</h2>
          <p>{t("home.honestyBody")}</p>
          <TierLegend />
        </section>

        <section id="save" className="howto__sec" aria-labelledby="save-title">
          <h2 id="save-title">{t("howto.saveTitle")}</h2>
          <p>{t("start.anonNote")}</p>
        </section>

        <section id="source" className="howto__sec" aria-labelledby="source-title">
          <h2 id="source-title">{t("howto.sourceTitle")}</h2>
          <p>{t("howto.sourceBody")}</p>
        </section>

        <section className="howto__sec howto__cta" aria-labelledby="howto-cta-title">
          <h2 id="howto-cta-title">{t("howto.ctaTitle")}</h2>
          <StartCta links={false} />
        </section>
      </div>
    </div>
  );
}
