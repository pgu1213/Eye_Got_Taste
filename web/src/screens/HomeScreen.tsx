"use client";

import { QuickGuide, StartCta } from "@/components/StartCta";
import { t } from "@/lib/i18n";

function Sample() {
  const rows = [
    ["sampleAttr1", "sampleAttr1Pole", "A"],
    ["sampleAttr2", "sampleAttr2Pole", "M"],
    ["sampleAttr3", "sampleAttr3Pole", "M"],
  ] as const;
  return (
    <figure className="specimen" aria-labelledby="specimen-cap">
      <div className="specimen__head">
        <p className="specimen__title">{t("home.sampleTitle")}</p>
        <div className="tag-row">
          <span className="tag tag--solid">
            {t("collection.strengthLabel")} {t("strength.strong")}
          </span>
          <span className="tag">{t("status.new")}</span>
        </div>
      </div>
      <dl className="specimen__attrs">
        {rows.map(([a, p, tier], i) => (
          <div key={a}>
            <dt>{t(`home.${a}`)}</dt>
            <dd>
              <span className="mark mark--draw" style={{ ["--i" as string]: i }}>
                {t(`home.${p}`)}
              </span>{" "}
              <span className="specimen__side">{t("home.sampleSide")}</span>
            </dd>
            <dd>
              <span className={`tag tag--tier-${tier}`}>{t(`tier.${tier}`)}</span>
            </dd>
          </div>
        ))}
      </dl>
      <ul className="specimen__tokens">
        {[
          ["color.background", "#D7D1C8"],
          ["color.text", "#322D27"],
          ["color.accent", "#C24B71"],
        ].map(([k, v]) => (
          <li key={k}>
            <span className="swatch" style={{ background: v }} aria-hidden="true" />
            <code>{k}</code>
            <span className="mono">{v}</span>
          </li>
        ))}
      </ul>
      <figcaption id="specimen-cap">
        <strong>{t("home.sample")}</strong> {t("home.sampleCaption")}
      </figcaption>
    </figure>
  );
}

export function HomeScreen() {
  return (
    <>
      <section className="hero wrap">
        <div className="hero__text">
          <h1 className="hero__title">
            {t("home.titleBefore")}
            <span className="mark mark--draw">{t("home.titleMark")}</span>
            {t("home.titleAfter")}
          </h1>
          <p className="hero__lead">{t("home.lead")}</p>
          <StartCta />
        </div>
        <Sample />
      </section>

      <div className="wrap">
        <QuickGuide />
      </div>
    </>
  );
}
