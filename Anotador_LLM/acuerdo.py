"""Acuerdo entre el gold congelado (anotador humano) y el anotador automatico (Gemini).

    python acuerdo.py                      # anotacion final de Gemini
    python acuerdo.py --intento 1          # su primera respuesta, sin correcciones
    python acuerdo.py --particion prueba

Por defecto quedan fuera los dos ADR resueltos como ejemplo en la guia (DFE 0006
y 0011): Gemini los recibe ya anotados en las instrucciones (--con-ejemplos los incluye).

1. Lo estructural de CQ1-8, que tiene respuesta unica:
   - decision: coincide si las evidencias se solapan (mismo criterio que evaluar_b1);
   - alternativas: P/R/F1 con el gold como referencia, y alternativa elegida;
   - estado normalizado: kappa de Cohen sobre los ADR ("sin estado" es una categoria);
   - relaciones (tipo, nuevo, afectado) declaradas por cada ADR: P/R/F1;
   - tema: para cada par de ADR del mismo repositorio, si comparten tema; kappa sobre los pares.
2. Todos los elementos con evidencia (lo interpretativo de CQ9-17 incluido):
   - deteccion: se emparejan las evidencias de los dos por solape en el texto del ADR,
     primero dentro de la misma categoria y luego entre categorias; P/R/F1;
   - categoria: kappa de Cohen sobre los pares emparejados y matriz de confusion;
   - polaridad: kappa sobre los pares en que los dos dicen argumento o consecuencia.
Escribe segundo_anotador/acuerdo.md (o acuerdo_intento1.md).
"""
from __future__ import annotations

import argparse
import csv
import itertools
import json
from collections import Counter

import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent / "Prototipo"))  # comun.py y evaluar_b1.py
from comun import CORPUS, particion, texto_adr  # noqa: E402
from evaluar_b1 import _g, _norm, _out, _solapa, prf  # noqa: E402
from csv_a_grafo import adr_id, construir, leer_hoja  # noqa: E402

SALIDA = AQUI / "segundo_anotador"
# Resueltos en la §5 de la guia: los dos anotadores los vieron ya anotados
EJEMPLOS = {("DFE-Digital/early-years-foundation-recovery", "0006-content-storage-strategy.md"),
            ("DFE-Digital/early-years-foundation-recovery", "0011-contentful.md")}
CATEGORIA = {
    "DecisionStatement": "decision", "JustificationStatement": "justificacion",
    "ContextStatement": "contexto", "ProblemStatement": "problema", "DecisionDriverStatement": "driver",
    "ConfirmationStatement": "confirmacion", "AdditionalInformationStatement": "info_adicional",
    "Alternative": "alternativa", "StatusStatement": "estado", "RelationshipStatement": "relacion",
    "ProArgumentStatement": "argumento", "ConArgumentStatement": "argumento",
    "NeutralArgumentStatement": "argumento", "PositiveConsequenceStatement": "consecuencia",
    "NegativeConsequenceStatement": "consecuencia", "NeutralConsequenceStatement": "consecuencia",
    "DecisionMakerStatement": "participante", "ConsultedParticipantStatement": "participante",
    "InformedParticipantStatement": "participante",
}
POLARIDAD = {"Pro": "positiva", "Positive": "positiva", "Con": "negativa", "Negative": "negativa",
             "Neutral": "neutra"}


def kappa(pares: list[tuple]) -> float | None:
    """Kappa de Cohen de dos anotadores sobre las mismas unidades."""
    n = len(pares)
    if not n:
        return None
    po = sum(a == b for a, b in pares) / n
    ca, cb = Counter(a for a, _ in pares), Counter(b for _, b in pares)
    pe = sum(ca[c] * cb[c] for c in ca) / n ** 2
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def evidencias(G, a):
    """Nodos con evidencia que pertenecen al ADR a (en las relaciones, las que declara)."""
    return list(dict.fromkeys(  # la alternativa elegida sale dos veces (considers y selects)
        v for _, v, d in G.out_edges(a, data=True)
        if d.get("relation") not in ("sourceADR", "targetADR") and G.nodes[v].get("type") in CATEGORIA))


def polaridad(G, n):
    t = G.nodes[n]["type"]
    return next((p for k, p in POLARIDAD.items() if t.startswith(k)), None)


def emparejar(texto, G1, n1, G2, n2):
    """Pares (gold, gemini) por solape de evidencia; primero misma categoria, luego cualquiera."""
    pares, libres = [], list(n2)
    for misma in (True, False):
        for x in n1:
            if any(x == p[0] for p in pares):
                continue
            for y in libres:
                if misma and CATEGORIA[G1.nodes[x]["type"]] != CATEGORIA[G2.nodes[y]["type"]]:
                    continue
                if _solapa(texto, G1.nodes[x].get("evidenceText"), G2.nodes[y].get("evidenceText")):
                    pares.append((x, y))
                    libres.remove(y)
                    break
    return pares


def fmt(x, d=2):
    return "–" if x is None else f"{x:.{d}f}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--intento", choices=("final", "1"), default="final")
    ap.add_argument("--particion", choices=("desarrollo", "prueba"))
    ap.add_argument("--con-ejemplos", action="store_true", help="incluye los dos ADR resueltos en la guia")
    ap.add_argument("--codebook", action="store_true", help="mide la v1.2 (segundo_anotador_codebook/)")
    args = ap.parse_args()
    global SALIDA
    if args.codebook:
        SALIDA = AQUI / "segundo_anotador_codebook"
    hoja = SALIDA / ("anotaciones_gemini.csv" if args.intento == "final" else "anotaciones_gemini_intento1.csv")
    H = _g(json.load(open(CORPUS / "anotacion" / "gold_anotado.json", encoding="utf-8")))
    M, _, _ = construir(leer_hoja(hoja))
    part = particion()
    subset = [(r["repo"], r["filename"]) for r in csv.DictReader(open(CORPUS / "anotacion_subset.csv", encoding="utf-8"))
              if (not args.particion or part[f"{r['repo']}|{r['filename']}"] == args.particion)
              and (args.con_ejemplos or (r["repo"], r["filename"]) not in EJEMPLOS)]

    dec_ok = elegida_ok = elegida_n = 0
    alt = [0, 0, 0]
    rel = [0, 0, 0]
    estados, temas_pares = [], []
    det = {"tp": 0, "h": 0, "m": 0}
    cat_pares, pol_pares = [], []
    solo_h, solo_m = Counter(), Counter()
    temas = {}
    for repo, archivo in subset:
        a = adr_id(repo, archivo)
        texto = texto_adr(repo, archivo)
        ev = lambda G, n: G.nodes[n].get("evidenceText", "")  # noqa: E731

        dh, dm = _out(H, a, "hasDecisionStatement"), _out(M, a, "hasDecisionStatement")
        dec_ok += bool(dh and dm and _solapa(texto, ev(H, dh[0]), ev(M, dm[0])))

        ah, am = _out(H, a, "considersAlternative"), _out(M, a, "considersAlternative")

        def alt_igual(x, y):
            nh, nm = _norm(H.nodes[x].get("alternativeName")), _norm(M.nodes[y].get("alternativeName"))
            return (nh and nm and (nh == nm or nh in nm or nm in nh)) or _solapa(texto, ev(H, x), ev(M, y))
        usados, tp = set(), 0
        for y in am:
            for x in ah:
                if x not in usados and alt_igual(x, y):
                    usados.add(x)
                    tp += 1
                    break
        alt = [alt[0] + tp, alt[1] + len(am), alt[2] + len(ah)]
        sh, sm = _out(H, a, "selectsAlternative"), _out(M, a, "selectsAlternative")
        if sh:
            elegida_n += 1
            elegida_ok += bool(sm) and alt_igual(sh[0], sm[0])

        def estado(G):
            s = _out(G, a, "hasStatusStatement")
            return (_out(G, s[0], "hasNormalizedStatus") or ["sin estado"])[0].removeprefix("status_") if s else "sin estado"
        estados.append((estado(H), estado(M)))

        def rels(G):
            out = set()
            for n in _out(G, a, "declaringADR"):
                src = [u for u, _, d in G.in_edges(n, data=True) if d.get("relation") == "sourceADR"]
                dst = [u for u, _, d in G.in_edges(n, data=True) if d.get("relation") == "targetADR"]
                out.add((tuple(_out(G, n, "relationType")), tuple(src), tuple(dst)))
            return out
        rh, rm = rels(H), rels(M)
        rel = [rel[0] + len(rh & rm), rel[1] + len(rm), rel[2] + len(rh)]
        temas[(repo, archivo)] = (set(_out(H, a, "hasTopic")), set(_out(M, a, "hasTopic")))

        nh, nm = evidencias(H, a), evidencias(M, a)
        pares = emparejar(texto, H, nh, M, nm)
        det = {"tp": det["tp"] + len(pares), "h": det["h"] + len(nh), "m": det["m"] + len(nm)}
        for x, y in pares:
            cx, cy = CATEGORIA[H.nodes[x]["type"]], CATEGORIA[M.nodes[y]["type"]]
            cat_pares.append((cx, cy))
            if cx == cy and cx in ("argumento", "consecuencia"):
                pol_pares.append((polaridad(H, x), polaridad(M, y)))
        emparejados_h, emparejados_m = {x for x, _ in pares}, {y for _, y in pares}
        solo_h.update(CATEGORIA[H.nodes[x]["type"]] for x in nh if x not in emparejados_h)
        solo_m.update(CATEGORIA[M.nodes[y]["type"]] for y in nm if y not in emparejados_m)

    for (k1, (h1, m1)), (k2, (h2, m2)) in itertools.combinations(temas.items(), 2):
        if k1[0] == k2[0]:
            temas_pares.append((bool(h1 & h2), bool(m1 & m2)))

    n = len(subset)
    lineas = [f"# Acuerdo humano (gold congelado) vs Gemini ({args.intento})", "",
              f"Hoja de Gemini: `{hoja.name}` · ADR: {n}" + (f" · particion {args.particion}" if args.particion else ""),
              "", "## 1. Estructural (CQ1-8)", "", "| Medida | Valor |", "|---|---|",
              f"| Decision coincidente | {dec_ok}/{n} |"]
    p, r, f1 = prf(*alt)
    lineas += [f"| Alternativas P / R / F1 (gold = referencia) | {fmt(p)} / {fmt(r)} / {fmt(f1)} (tp={alt[0]}, gemini={alt[1]}, gold={alt[2]}) |",
               f"| Alternativa elegida coincidente | {elegida_ok}/{elegida_n} |",
               f"| Estado normalizado: acuerdo / kappa | {sum(a == b for a, b in estados)}/{n} / {fmt(kappa(estados))} |"]
    p, r, f1 = prf(*rel)
    lineas += [f"| Relaciones P / R / F1 | {fmt(p)} / {fmt(r)} / {fmt(f1)} (tp={rel[0]}, gemini={rel[1]}, gold={rel[2]}) |",
               f"| Tema, pares del mismo repositorio: acuerdo / kappa | {sum(a == b for a, b in temas_pares)}/{len(temas_pares)} / {fmt(kappa(temas_pares))} |",
               "", "## 2. Elementos con evidencia (todas las categorias)", ""]
    p, r, f1 = prf(det["tp"], det["m"], det["h"])
    lineas += [f"Deteccion: P={fmt(p)} R={fmt(r)} F1={fmt(f1)} (emparejadas={det['tp']}, gemini={det['m']}, gold={det['h']})",
               "", f"Categoria sobre los emparejados: acuerdo {sum(a == b for a, b in cat_pares)}/{len(cat_pares)}, "
               f"kappa = {fmt(kappa(cat_pares))}",
               f"Polaridad (argumento y consecuencia): acuerdo {sum(a == b for a, b in pol_pares)}/{len(pol_pares)}, "
               f"kappa = {fmt(kappa(pol_pares))}", ""]

    cats = sorted({c for par in cat_pares for c in par} | set(solo_h) | set(solo_m))
    conf = Counter(cat_pares)
    lineas += ["Matriz de confusion (filas: gold; columnas: Gemini; «sin par» = no emparejada):", "",
               "| gold \\ Gemini | " + " | ".join(cats) + " | sin par |", "|---" * (len(cats) + 2) + "|"]
    for c in cats:
        lineas.append(f"| {c} | " + " | ".join(str(conf[(c, d)] or "") for d in cats) + f" | {solo_h[c] or ''} |")
    lineas.append("| sin par | " + " | ".join(str(solo_m[d] or "") for d in cats) + " | |")

    lineas += ["", "Por categoria (deteccion con la categoria del gold; kappa de una categoria frente al resto):", "",
               "| Categoria | gold | Gemini | P | R | F1 | kappa |", "|---|---|---|---|---|---|---|"]
    for c in cats:
        tp = conf[(c, c)]
        ng = sum(v for (x, _), v in conf.items() if x == c) + solo_h[c]
        nm = sum(v for (_, y), v in conf.items() if y == c) + solo_m[c]
        p, r, f1 = prf(tp, nm, ng)
        k = kappa([(x == c, y == c) for x, y in cat_pares])
        lineas.append(f"| {c} | {ng} | {nm} | {fmt(p)} | {fmt(r)} | {fmt(f1)} | {fmt(k)} |")

    informe = "\n".join(lineas) + "\n"
    nombre = "acuerdo.md" if args.intento == "final" else "acuerdo_intento1.md"
    if args.particion:
        nombre = nombre.replace(".md", f"_{args.particion}.md")
    (SALIDA / nombre).write_text(informe, encoding="utf-8")
    print(informe)
    print("Escrito", SALIDA / nombre)


if __name__ == "__main__":
    main()
