"""Bloque 1 completo: TODAS las categorias del esquema, tambien las de juicio.

    python evaluar_b1_completo.py --particion desarrollo
    python evaluar_b1_completo.py --particion prueba

evaluar_b1.py mide solo lo estructural (decision, alternativas, relaciones, estado).
Aqui se compara el grafo del pipeline con el gold en las doce categorias con evidencia
(contexto, problema, driver, justificacion, argumento, consecuencia, participante,
info_adicional...), con el MISMO criterio que acuerdo.py aplico a Gemini el 17-10
(emparejamiento por solape de evidencia >= 50 %), de modo que Gemini frente al gold
sirve de techo en los mismos ADR. No se anade ningun umbral nuevo.

Tres capas:
  1. deteccion por categoria (P/R/F1 por solape literal), con el techo de Gemini;
  2. sobre los emparejados: categoria (kappa), polaridad (kappa) y, en los argumentos,
     si cuelgan de la misma alternativa;
  3. similitud semantica: P/R/F1 «blandos» por coseno entre las evidencias de la misma
     categoria (emparejamiento voraz al estilo de BERTScore, con incrustaciones de
     oracion bge-base-en-v1.5, las mismas del RAG). No usa umbral: se reporta junto a
     dos lineas de referencia (coseno medio con evidencias de la misma categoria de
     OTROS ADR y entre evidencias distintas del MISMO ADR).
     Responde «¿hablan de lo mismo aunque no citen la misma frase?». El coseno no
     distingue una negacion (OBS-4), asi que es una medida de tema, no de respaldo.

Escribe registros/b1_completo_<particion>.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict

import numpy as np

from comun import CORPUS, DATOS, REGISTROS, particion, texto_adr

sys.path.insert(0, str(CORPUS / "anotacion"))
sys.path.insert(0, str(CORPUS.parents[1] / "Anotador_LLM"))
from acuerdo import CATEGORIA, EJEMPLOS, SALIDA, emparejar, evidencias, fmt, kappa, polaridad  # noqa: E402
from csv_a_grafo import adr_id, construir, leer_hoja  # noqa: E402
from evaluar_b1 import _g, _norm, _out, _solapa, prf  # noqa: E402
from rag import _emb  # noqa: E402


def cat(G, n):
    return CATEGORIA[G.nodes[n]["type"]]


def ev(G, n):
    return G.nodes[n].get("evidenceText", "") or ""


def alternativa_de(G, n):
    """Alternativa de la que cuelga un argumento (arista Alternative -argumentAlternative-> argumento)."""
    return next((u for u, _, d in G.in_edges(n, data=True) if d.get("relation") == "argumentAlternative"), None)


def comparar(texto, H, a, M, b):
    """Gold H (ADR a) frente a un sistema M (ADR b): pares, confusion y sobrantes por categoria."""
    nh, nm = evidencias(H, a), evidencias(M, b)
    pares = emparejar(texto, H, nh, M, nm)
    eh, em = {x for x, _ in pares}, {y for _, y in pares}
    return nh, nm, pares, Counter(cat(H, x) for x in nh if x not in eh), Counter(cat(M, y) for y in nm if y not in em)


def tabla_det(conf, solo_h, solo_m):
    out = {}
    for c in sorted({x for par in conf for x in par} | set(solo_h) | set(solo_m)):
        ng = sum(v for (x, _), v in conf.items() if x == c) + solo_h[c]
        nm = sum(v for (_, y), v in conf.items() if y == c) + solo_m[c]
        out[c] = (ng, nm, *prf(conf[(c, c)], nm, ng))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="desarrollo")
    ap.add_argument("--sin-semantica", action="store_true", help="omite la capa 3 (no carga bge)")
    args = ap.parse_args()
    H = _g(json.load(open(CORPUS / "anotacion" / "gold_anotado.json", encoding="utf-8")))
    Gm, _, _ = construir(leer_hoja(SALIDA / "anotaciones_gemini.csv"))

    conf, solo_h, solo_m = Counter(), Counter(), Counter()          # pipeline
    conf_g, solo_hg, solo_mg = Counter(), Counter(), Counter()      # Gemini (techo)
    pol, pol_g, arg_alt = [], [], [0, 0]
    textos = defaultdict(lambda: defaultdict(lambda: ([], [])))      # adr -> categoria -> (gold, pipeline)
    n_adr = n_techo = 0
    for clave, p in particion().items():
        repo, archivo = clave.split("|")
        a = adr_id(repo, archivo)
        if p != args.particion or not _out(H, a, "hasDecisionStatement"):
            continue
        f = DATOS / "grafos" / args.particion / f"{a}.json"
        if not f.exists():
            print("sin corrida:", clave)
            continue
        P = _g(json.load(open(f, encoding="utf-8"))["grafo"])
        texto = texto_adr(repo, archivo)
        n_adr += 1

        nh, nm, pares, sh, sm = comparar(texto, H, a, P, a)
        conf.update((cat(H, x), cat(P, y)) for x, y in pares)
        solo_h.update(sh)
        solo_m.update(sm)
        for x, y in pares:
            if cat(H, x) == cat(P, y) and cat(H, x) in ("argumento", "consecuencia"):
                pol.append((polaridad(H, x), polaridad(P, y)))
            if cat(H, x) == cat(P, y) == "argumento":
                ah, am = alternativa_de(H, x), alternativa_de(P, y)
                if ah and am:
                    n1, n2 = _norm(H.nodes[ah].get("alternativeName")), _norm(P.nodes[am].get("alternativeName"))
                    arg_alt[0] += bool((n1 and n2 and (n1 == n2 or n1 in n2 or n2 in n1))
                                       or _solapa(texto, ev(H, ah), ev(P, am)))
                arg_alt[1] += 1
        for x in nh:
            textos[a][cat(H, x)][0].append(ev(H, x))
        for y in nm:
            textos[a][cat(P, y)][1].append(ev(P, y))

        if (repo, archivo) not in EJEMPLOS:                          # Gemini los vio resueltos en la guia
            n_techo += 1
            _, _, pares_g, shg, smg = comparar(texto, H, a, Gm, a)
            conf_g.update((cat(H, x), cat(Gm, y)) for x, y in pares_g)
            solo_hg.update(shg)
            solo_mg.update(smg)
            pol_g += [(polaridad(H, x), polaridad(Gm, y)) for x, y in pares_g
                      if cat(H, x) == cat(Gm, y) and cat(H, x) in ("argumento", "consecuencia")]

    det, det_g = tabla_det(conf, solo_h, solo_m), tabla_det(conf_g, solo_hg, solo_mg)
    cats = sorted(set(det) | set(det_g))
    tot = lambda c, sh_, sm_: (sum(c.values()), sum(c.values()) + sum(sm_.values()), sum(c.values()) + sum(sh_.values()))  # noqa: E731
    L = [f"# Bloque 1 completo · particion {args.particion} · {n_adr} ADR anotados", "",
         "Criterio de emparejamiento: el de `acuerdo.py` (solape de evidencia >= 50 % de la mas corta; "
         "primero dentro de la misma categoria y luego entre categorias). "
         f"Techo = Gemini frente al gold en {n_techo} ADR" + (" (sin los 2 ejemplos de la guia)." if n_techo != n_adr else "."),
         "", "## 1. Deteccion por categoria (solape literal)", "",
         "| Categoria | gold | pipeline | P | R | F1 | F1 de Gemini (techo) |", "|---|---|---|---|---|---|---|"]
    for c in cats:
        ng, nm, p, r, f1 = det.get(c, (0, 0, None, None, None))
        L.append(f"| {c} | {ng} | {nm} | {fmt(p)} | {fmt(r)} | {fmt(f1)} | {fmt(det_g[c][4]) if c in det_g else '–'} |")
    tp, np_, ng = tot(conf, solo_h, solo_m)
    tpg, npg, ngg = tot(conf_g, solo_hg, solo_mg)
    p, r, f1 = prf(tp, np_, ng)
    L += [f"| **cualquier categoria** | {ng} | {np_} | {fmt(p)} | {fmt(r)} | {fmt(f1)} | {fmt(prf(tpg, npg, ngg)[2])} |", "",
          "«Cualquier categoria» cuenta un par aunque el pipeline le haya puesto otra categoria; "
          "las filas por categoria exigen la misma.", "",
          "## 2. Sobre los elementos emparejados", "",
          "| Medida | pipeline | Gemini (techo) |", "|---|---|---|"]
    cp = [k for k, v in conf.items() for _ in range(v)]
    cg = [k for k, v in conf_g.items() for _ in range(v)]
    L += [f"| Categoria: acuerdo / kappa | {sum(a == b for a, b in cp)}/{len(cp)} / {fmt(kappa(cp))} "
          f"| {sum(a == b for a, b in cg)}/{len(cg)} / {fmt(kappa(cg))} |",
          f"| Polaridad (argumento y consecuencia): acuerdo / kappa | {sum(a == b for a, b in pol)}/{len(pol)} / {fmt(kappa(pol))} "
          f"| {sum(a == b for a, b in pol_g)}/{len(pol_g)} / {fmt(kappa(pol_g))} |",
          f"| Argumento colgado de la misma alternativa | {arg_alt[0]}/{arg_alt[1]} | – |", "",
          "Matriz de confusion (filas: gold; columnas: pipeline; «sin par» = no emparejada):", "",
          "| gold \\ pipeline | " + " | ".join(cats) + " | sin par |", "|---" * (len(cats) + 2) + "|"]
    for c in cats:
        L.append(f"| {c} | " + " | ".join(str(conf[(c, d)] or "") for d in cats) + f" | {solo_h[c] or ''} |")
    L.append("| sin par | " + " | ".join(str(solo_m[d] or "") for d in cats) + " | |")

    if not args.sin_semantica:
        L += ["", "## 3. Similitud semantica (coseno, bge-base-en-v1.5; sin umbral)", "",
              "P blanda = media, sobre las evidencias del pipeline, del mayor coseno con una evidencia del gold de la "
              "misma categoria y el mismo ADR (0 si el gold no tiene ninguna); R blanda = lo mismo desde el gold. "
              "Dos lineas de referencia, porque dos frases del mismo ADR ya se parecen por hablar del mismo asunto: "
              "«otro ADR» = coseno medio entre evidencias del gold de esa categoria de ADR distintos; "
              "«mismo ADR» = coseno medio entre evidencias DISTINTAS del gold de esa categoria dentro de un ADR. "
              "Una R blanda cercana a «mismo ADR» significa «mismo documento», no «misma frase».", "",
              "| Categoria | P blanda | R blanda | F1 blanda | otro ADR | mismo ADR | F1 literal |", "|---|---|---|---|---|---|---|"]
        unicos = sorted({t for d in textos.values() for g, s in d.values() for t in g + s})
        vec = dict(zip(unicos, _emb().encode(unicos, normalize_embeddings=True, batch_size=64)))
        rng = np.random.default_rng(0)
        for c in cats:
            ps, rs, por_adr = [], [], []
            for a, d in textos.items():
                g, s = d[c] if c in d else ([], [])
                if g:
                    por_adr.append(np.array([vec[t] for t in g]))
                if g and s:
                    sim = np.array([vec[t] for t in s]) @ np.array([vec[t] for t in g]).T
                    ps += sim.max(axis=1).tolist()
                    rs += sim.max(axis=0).tolist()
                else:
                    ps += [0.0] * len(s)
                    rs += [0.0] * len(g)
            if not ps and not rs:
                continue
            p = float(np.mean(ps)) if ps else None
            r = float(np.mean(rs)) if rs else None
            f1 = 2 * p * r / (p + r) if p and r else None
            azar = None
            if len(por_adr) > 1:                                       # pares de ADR distintos, semilla fija
                idx = [(i, j) for i in range(len(por_adr)) for j in range(len(por_adr)) if i != j]
                muestra = [idx[k] for k in rng.choice(len(idx), size=min(500, len(idx)), replace=False)]
                azar = float(np.mean([(por_adr[i] @ por_adr[j].T).mean() for i, j in muestra]))
            dentro = [float((m @ m.T)[np.triu_indices(len(m), 1)].mean()) for m in por_adr if len(m) > 1]
            mismo = float(np.mean(dentro)) if dentro else None
            L.append(f"| {c} | {fmt(p)} | {fmt(r)} | {fmt(f1)} | {fmt(azar)} | {fmt(mismo)} | {fmt(det[c][4]) if c in det else '–'} |")

    informe = "\n".join(L) + "\n"
    salida = REGISTROS / f"b1_completo_{args.particion}.md"
    salida.write_text(informe, encoding="utf-8")
    print(informe)
    print("Escrito", salida)


if __name__ == "__main__":
    main()
