"""양식 개념 (python -m pipeline styles, 구현 명세 W1의 '양식 개념').

1. 수집한 참조의 기관 양식 용어(institution_terms.style)를 세어 8장 이상인 용어만 후보로 올린다.
2. 후보마다 Getty AAT '양식과 시대' 분면(aat:300264088) 아래에서 이름(우선 이름 또는 다른 이름)이
   정확히 일치하는 항목을 찾는다. 하나로 정해지면 reviewed, 여럿이거나 없으면 held.
3. 정해진 식별자를 Getty에 다시 물어 이름이 일치하는지 확인한다(W1 완료 기준 3).
4. Wikidata에서 AAT 식별자 속성(P1014)으로 항목을 찾아 한국어 이름과 설명, 영향 관계(P737)를 얻는다.
5. 결과를 kb/concepts/styles/*.yaml로 쓴다. 이 폴더는 이 명령이 통째로 만든다.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from pipeline.http import PoliteClient

ROOT = Path(__file__).resolve().parent.parent
STYLES_DIR = ROOT / "kb" / "concepts" / "styles"
MIN_REFS = 8
AAT_STYLES_FACET = "300264088"  # Styles and Periods Facet
GETTY_SPARQL = "https://vocab.getty.edu/sparql.json"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"

PREFIXES = """PREFIX aat: <http://vocab.getty.edu/aat/>
PREFIX gvp: <http://vocab.getty.edu/ontology#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
PREFIX skosxl: <http://www.w3.org/2008/05/skos-xl#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
"""


def term_counts(refs: Sequence[dict[str, Any]]) -> Counter[str]:
    c: Counter[str] = Counter()
    for r in refs:
        for t in dict.fromkeys((r.get("institution_terms") or {}).get("style") or []):
            if t and t.strip():
                c[t.strip()] += 1
    return c


def slug(term: str) -> str:
    s = unicodedata.normalize("NFKD", term).encode("ascii", "ignore").decode("ascii").lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s or "term"


def _lit(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _variants(term: str) -> list[str]:
    vs = [term, term.lower(), term.title(), term[:1].upper() + term[1:]]
    return list(dict.fromkeys(vs))


def _bindings(data: dict[str, Any]) -> list[dict[str, str]]:
    rows = (data.get("results") or {}).get("bindings") or []
    return [{k: v.get("value", "") for k, v in row.items()} for row in rows]


def _aat_id(uri: str) -> str:
    return uri.rstrip("/").rsplit("/", 1)[-1]


def getty(client: PoliteClient, query: str) -> list[dict[str, str]]:
    got = client.get_json("getty", GETTY_SPARQL, {"query": PREFIXES + query})
    return _bindings(got.data)


def check_facet(client: PoliteClient) -> str:
    rows = getty(
        client, f"SELECT ?l WHERE {{ aat:{AAT_STYLES_FACET} gvp:prefLabelGVP/skosxl:literalForm ?l }}"
    )
    label = rows[0]["l"] if rows else ""
    if "styles and periods" not in label.casefold():
        raise RuntimeError(
            f"aat:{AAT_STYLES_FACET}의 이름이 '{label}'입니다. 양식과 시대 분면 식별자를 확인하세요"
        )
    return label


def aat_matches(client: PoliteClient, term: str) -> list[dict[str, Any]]:
    """양식과 시대 분면 아래에서 이름이 정확히 일치하는 AAT 항목들 (대소문자 무시)."""
    values = " ".join(f"{_lit(v)}@en {_lit(v)}" for v in _variants(term))
    q = f"""SELECT DISTINCT ?subj ?pref ?note WHERE {{
  VALUES ?lit {{ {values} }}
  ?label skosxl:literalForm ?lit .
  ?subj skosxl:prefLabel|skosxl:altLabel ?label .
  ?subj skos:inScheme aat: ; gvp:broaderExtended aat:{AAT_STYLES_FACET} .
  OPTIONAL {{ ?subj gvp:prefLabelGVP/skosxl:literalForm ?pref }}
  OPTIONAL {{ ?subj skos:scopeNote/rdf:value ?note . FILTER(langMatches(lang(?note), "en")) }}
}}"""
    by_id: dict[str, dict[str, Any]] = {}
    for row in getty(client, q):
        aid = _aat_id(row["subj"])
        e = by_id.setdefault(aid, {"aat_id": aid, "pref_label": row.get("pref", ""), "scope_note": ""})
        if row.get("note") and not e["scope_note"]:
            e["scope_note"] = row["note"]
    return [by_id[k] for k in sorted(by_id)]


def aat_labels(client: PoliteClient, aat_id: str) -> list[str]:
    q = f"SELECT DISTINCT ?l WHERE {{ aat:{aat_id} (skosxl:prefLabel|skosxl:altLabel)/skosxl:literalForm ?l }}"
    return sorted({r["l"] for r in getty(client, q)})


def aat_links(client: PoliteClient, aat_id: str) -> dict[str, list[str]]:
    q = f"""SELECT DISTINCT ?broader ?related WHERE {{
  {{ aat:{aat_id} gvp:broaderPreferred ?broader }} UNION {{ aat:{aat_id} skos:related ?related }}
}}"""
    broader, related = set(), set()
    for r in getty(client, q):
        if r.get("broader"):
            broader.add(_aat_id(r["broader"]))
        if r.get("related"):
            related.add(_aat_id(r["related"]))
    return {"broader": sorted(broader), "related": sorted(related)}


def wikidata(client: PoliteClient, aat_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
    if not aat_ids:
        return {}
    values = " ".join(_lit(a) for a in sorted(set(aat_ids)))
    q = f"""SELECT ?aat ?item ?koLabel ?koDesc ?enLabel ?inf WHERE {{
  VALUES ?aat {{ {values} }}
  ?item wdt:P1014 ?aat .
  OPTIONAL {{ ?item rdfs:label ?koLabel FILTER(lang(?koLabel) = "ko") }}
  OPTIONAL {{ ?item schema:description ?koDesc FILTER(lang(?koDesc) = "ko") }}
  OPTIONAL {{ ?item rdfs:label ?enLabel FILTER(lang(?enLabel) = "en") }}
  OPTIONAL {{ ?item wdt:P737 ?inf }}
}}"""
    got = client.get_json("wikidata", WIKIDATA_SPARQL, {"query": q, "format": "json"})
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for row in _bindings(got.data):
        qid = _aat_id(row["item"])
        e = out.setdefault(row["aat"], {}).setdefault(
            qid,
            {"qid": qid, "ko_label": "", "ko_desc": "", "en_label": "", "influenced_by": set()},
        )
        for k_src, k_dst in (("koLabel", "ko_label"), ("koDesc", "ko_desc"), ("enLabel", "en_label")):
            if row.get(k_src) and not e[k_dst]:
                e[k_dst] = row[k_src]
        if row.get("inf"):
            e["influenced_by"].add(_aat_id(row["inf"]))
    return {
        a: [v | {"influenced_by": sorted(v["influenced_by"])} for _, v in sorted(items.items())]
        for a, items in out.items()
    }


def build_concept(
    term: str,
    count: int,
    cid: str,
    matches: list[dict[str, Any]],
    verified: bool,
    links: dict[str, list[str]],
    wd: list[dict[str, Any]],
    min_refs: int = MIN_REFS,
) -> dict[str, Any]:
    one = matches[0] if len(matches) == 1 else None
    aat_id = one["aat_id"] if one and verified else None
    wd_one = wd[0] if len(wd) == 1 else None
    en_label = (one or {}).get("pref_label") or term
    en_def = (one or {}).get("scope_note") or ""
    text_src = {"label_en": "aat_pref_label" if one else "institution_term"}
    if not en_def:
        en_def = f"Style or period term '{term}' used in institution records."
        text_src["definition_en"] = "fallback_template"
    else:
        text_src["definition_en"] = "aat_scope_note"
    ko_label = (wd_one or {}).get("ko_label") or ""
    ko_def = (wd_one or {}).get("ko_desc") or ""
    text_src["label_ko"] = "wikidata" if ko_label else "fallback_en"
    text_src["definition_ko"] = "wikidata_description" if ko_def else "fallback_en"
    sources: list[dict[str, Any]] = [
        {"type": "institution", "field": "aic.style_titles", "term": term, "count": count}
    ]
    if aat_id:
        sources.append(
            {
                "type": "aat",
                "id": aat_id,
                "url": f"http://vocab.getty.edu/page/aat/{aat_id}",
                "match": "exact_label",
                "verified": True,
            }
        )
    if aat_id and wd_one:
        sources.append({"type": "wikidata", "id": wd_one["qid"], "via": "P1014"})
    status = "reviewed" if (aat_id and count >= min_refs) else "held"
    c: dict[str, Any] = {
        "id": cid,
        "kind": "style",
        "term": term,
        "label": {"ko": ko_label or en_label, "en": en_label},
        "definition": {"ko": ko_def or en_def, "en": en_def},
        "status": status,
        "tier": "C",
        "aat_id": aat_id,
        "wikidata_id": wd_one["qid"] if (aat_id and wd_one) else None,
        "reference_count": count,
        "sources": sources,
        "text_sources": text_src,
    }
    if not aat_id:
        c["held_reason"] = (
            "aat_no_match"
            if not matches
            else "aat_ambiguous"
            if len(matches) > 1
            else "aat_label_not_verified"
        )
        if matches:
            c["aat_candidates"] = [m["aat_id"] for m in matches]
    if aat_id:
        c["aat_broader"] = links.get("broader", [])
        c["aat_related"] = links.get("related", [])
        if wd_one:
            c["wikidata_influenced_by"] = wd_one["influenced_by"]
        if len(wd) > 1:
            c["wikidata_candidates"] = [w["qid"] for w in wd]
    return c


def run(
    client: PoliteClient, refs: Sequence[dict[str, Any]], out_dir: Path = STYLES_DIR, min_refs: int = MIN_REFS
) -> dict[str, Any]:
    counts = term_counts(refs)
    candidates = sorted((t for t, n in counts.items() if n >= min_refs), key=lambda t: (-counts[t], t))
    facet = check_facet(client)
    found: dict[str, tuple[list[dict[str, Any]], bool, dict[str, list[str]]]] = {}
    for t in candidates:
        ms = aat_matches(client, t)
        verified = False
        links: dict[str, list[str]] = {}
        if len(ms) == 1:
            labels = aat_labels(client, ms[0]["aat_id"])
            verified = t.casefold() in {lab.casefold() for lab in labels}
            if verified:
                links = aat_links(client, ms[0]["aat_id"])
        found[t] = (ms, verified, links)
    unique_ids = [m[0]["aat_id"] for m, v, _ in found.values() if len(m) == 1 and v]
    wd = wikidata(client, unique_ids)

    used: set[str] = set()
    concepts = []
    for t in candidates:
        base = f"style.{slug(t)}"
        cid, k = base, 2
        while cid in used:
            cid, k = f"{base}_{k}", k + 1
        used.add(cid)
        ms, verified, links = found[t]
        aid = ms[0]["aat_id"] if len(ms) == 1 else None
        concepts.append(
            build_concept(t, counts[t], cid, ms, verified, links, wd.get(aid or "", []), min_refs)
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("*.yaml"):
        old.unlink()
    for c in concepts:
        path = out_dir / f"{c['id'].split('.', 1)[1]}.yaml"
        path.write_text(yaml.safe_dump(c, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return {
        "facet_label": facet,
        "terms_total": len(counts),
        "candidates": len(candidates),
        "reviewed": sum(1 for c in concepts if c["status"] == "reviewed"),
        "held": {c["term"]: c.get("held_reason") for c in concepts if c["status"] != "reviewed"},
        "top_terms": counts.most_common(40),
    }


def load_styles(styles_dir: Path = STYLES_DIR) -> list[dict[str, Any]]:
    out = []
    for p in sorted(styles_dir.glob("*.yaml")):
        d = yaml.safe_load(p.read_text(encoding="utf-8"))
        if d and d.get("kind") == "style":
            if not d.get("term"):
                raise ValueError(f"{p}: term이 없습니다")
            out.append(d)
    return sorted(out, key=lambda d: d["id"])


def style_relations(styles: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """양식 사이의 IS_A(AAT 상위), RELATED_TO(AAT 연관), INFLUENCED_BY(Wikidata P737). 둘 다 집합 안에 있을 때만."""
    by_aat = {s["aat_id"]: s["id"] for s in styles if s.get("aat_id")}
    by_wd = {s["wikidata_id"]: s["id"] for s in styles if s.get("wikidata_id")}
    rels = []
    related_pairs: set[tuple[str, str]] = set()
    for s in styles:
        for b in s.get("aat_broader") or []:
            if b in by_aat and by_aat[b] != s["id"]:
                rels.append(
                    {
                        "type": "IS_A",
                        "from": s["id"],
                        "to": by_aat[b],
                        "tier": "C",
                        "sources": [{"type": "aat", "property": "gvp:broaderPreferred"}],
                    }
                )
        for r in s.get("aat_related") or []:
            if r in by_aat and by_aat[r] != s["id"]:
                a, b = sorted((s["id"], by_aat[r]))
                if (a, b) not in related_pairs:
                    related_pairs.add((a, b))
                    rels.append(
                        {
                            "type": "RELATED_TO",
                            "from": a,
                            "to": b,
                            "tier": "C",
                            "sources": [{"type": "aat", "property": "skos:related"}],
                        }
                    )
        for q in s.get("wikidata_influenced_by") or []:
            if q in by_wd and by_wd[q] != s["id"]:
                rels.append(
                    {
                        "type": "INFLUENCED_BY",
                        "from": s["id"],
                        "to": by_wd[q],
                        "tier": "C",
                        "sources": [{"type": "wikidata", "property": "P737"}],
                    }
                )
    return sorted(rels, key=lambda r: (r["type"], r["from"], r["to"]))
