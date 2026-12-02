"""Analisis de sensibilidad a la referencia (observacion OBS-3 del Entregable 2).

Pregunta: ¿cambia la comparacion entre condiciones si la referencia no es el gold humano sino la
anotacion independiente y a ciegas de Gemini (Anotador_LLM/segundo_anotador/gemini_anotado.json)?

    python sensibilidad_referencia.py [--particion prueba] [--condiciones zep rag]

Por defecto solo se analiza zep, la condicion final de grafo (rediseno del 2026-11-11; plano y
jerarquico son el primer diseno). Con --condiciones se pueden anadir otras ya corridas.

1. Genera las preguntas del protocolo con respuestas_esperadas.generar() sobre el grafo de Gemini,
   exactamente con el mismo codigo que el protocolo oficial (no se toca el gold ni
   datos/consultas_protocolo.jsonl).
2. Empareja cada pregunta con la oficial por (cq, texto de la pregunta). CQ8 nombra el tema, y el
   nombre del tema de Gemini no coincide palabra por palabra con el del gold: se empareja por
   (repositorio, ADRs del tema) cuando el texto no coincide.
3. Reutiliza la respuesta guardada de cada condicion (datos/respuestas/<particion>_<cond>.jsonl) y
   la vuelve a puntuar con comparar.acierto() contra la respuesta esperada de Gemini Y contra la del
   gold, de modo que las dos referencias usan la misma puntuacion (la actual, que acepta ["none"]); el
   campo "acierto" guardado en el fichero no se usa. No llama a Qwen: las preguntas que solo existen
   con la referencia de Gemini se cuentan aparte, sin puntuar.

Salida: tabla por condicion y por CQ en pantalla y datos/sensibilidad_<particion>.json.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict

from comun import DATOS, TESIS
import respuestas_esperadas as R
from comparar import acierto

GEMINI = TESIS / "Anotador_LLM" / "segundo_anotador" / "gemini_anotado.json"
CONDICIONES = ["zep"]


def _cargar_jsonl(f):
    return [json.loads(x) for x in open(f, encoding="utf-8") if x.strip()]


def _clave_cq8(q):
    return (q["repo"], tuple(sorted(q["respaldo"])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="prueba")
    ap.add_argument("--condiciones", nargs="+", default=CONDICIONES)
    args = ap.parse_args()
    part = args.particion

    oficiales = [q for q in _cargar_jsonl(DATOS / "consultas_protocolo.jsonl") if q["particion"] == part]
    gem = [q for q in R.generar(R.C.cargar(GEMINI)) if q["particion"] == part]

    por_texto = {(q["cq"], q["pregunta"]): q for q in oficiales}
    por_cq8 = {_clave_cq8(q): q for q in oficiales if q["cq"] == "CQ8"}
    pareja = {}                                    # indice en gem -> pregunta oficial
    for i, q in enumerate(gem):
        o = por_texto.get((q["cq"], q["pregunta"]))
        if o is None and q["cq"] == "CQ8":
            o = por_cq8.get(_clave_cq8(q))
        if o is not None:
            pareja[i] = o
    usadas = {o["id"] for o in pareja.values()}
    solo_gem = [q for i, q in enumerate(gem) if i not in pareja]
    solo_gold = [o for o in oficiales if o["id"] not in usadas]
    cambia = [(o, gem[i]) for i, o in pareja.items() if o["esperada"] != gem[i]["esperada"]]

    print(f"Particion {part}: {len(oficiales)} preguntas oficiales (gold), {len(gem)} con la referencia Gemini")
    print(f"  emparejadas {len(pareja)} · solo gold {len(solo_gold)} · solo Gemini {len(solo_gem)} (sin respuesta, no se puntuan)")
    print(f"  emparejadas con distinta respuesta esperada: {len(cambia)}  {dict(Counter(o['cq'] for o, _ in cambia))}")
    for o, g in cambia:
        print(f"    {o['id']:<9} gold={o['esperada']}\n              gemini={g['esperada']}")
    for q in solo_gold:
        print(f"    solo gold   {q['id']:<9} {q['pregunta'][:110]}")
    for q in solo_gem:
        print(f"    solo Gemini {q['cq']:<9} {q['pregunta'][:110]}")

    filas, por_cq = {}, defaultdict(dict)
    for c in args.condiciones:
        f = DATOS / "respuestas" / f"{part}_{c}.jsonl"
        if not f.exists():
            print(f"  (sin respuestas de {c} en {part}: {f.name})")
            continue
        resp = {r["id"]: r for r in _cargar_jsonl(f)}
        # se vuelve a puntuar con el gold, igual que con Gemini (no se usa el "acierto" guardado)
        ok_gold = sum(bool(acierto(o, resp[o["id"]]["respuesta"])) for o in oficiales if o["id"] in resp)
        ok_emp_gold = ok_emp_gem = 0
        cq_gold, cq_gem, cq_n = Counter(), Counter(), Counter()
        for i, o in pareja.items():
            r = resp[o["id"]]
            a_gem = bool(acierto(gem[i], r["respuesta"]))
            a_gold = bool(acierto(o, r["respuesta"]))
            ok_emp_gold += a_gold
            ok_emp_gem += a_gem
            cq_n[o["cq"]] += 1
            cq_gold[o["cq"]] += a_gold
            cq_gem[o["cq"]] += a_gem
        filas[c] = {"gold_total": ok_gold, "n_total": len(oficiales),
                    "gold_emparejadas": ok_emp_gold, "gemini_emparejadas": ok_emp_gem, "n_emparejadas": len(pareja)}
        for k in cq_n:
            por_cq[k][c] = (cq_gold[k], cq_gem[k], cq_n[k])

    print(f"\nExactitud por condicion (las {len(pareja)} preguntas emparejadas; entre parentesis, las {len(oficiales)} oficiales con el gold)")
    print(f"  {'condicion':<20}{'gold':>10}{'Gemini':>10}{'dif':>6}   oficial")
    orden_gold = sorted(filas, key=lambda c: -filas[c]["gold_emparejadas"])
    for c in orden_gold:
        x = filas[c]
        print(f"  {c:<20}{x['gold_emparejadas']:>10}{x['gemini_emparejadas']:>10}"
              f"{x['gemini_emparejadas'] - x['gold_emparejadas']:>+6}   ({x['gold_total']}/{x['n_total']})")
    if len(filas) > 1:
        orden_gem = sorted(filas, key=lambda c: -filas[c]["gemini_emparejadas"])
        print(f"  orden con gold:   {' > '.join(orden_gold)}")
        print(f"  orden con Gemini: {' > '.join(orden_gem)}")

    print("\nPor CQ (aciertos gold -> Gemini / n):")
    for k in sorted(por_cq):
        print(f"  {k:<5} " + "  ".join(f"{c} {g}->{m}/{n}" for c, (g, m, n) in por_cq[k].items()))

    out = {"particion": part, "condiciones_analizadas": list(filas), "n_oficiales": len(oficiales), "n_gemini": len(gem), "n_emparejadas": len(pareja),
           "solo_gold": [q["id"] for q in solo_gold], "solo_gemini": [q["pregunta"] for q in solo_gem],
           "cambia_esperada": [{"id": o["id"], "gold": o["esperada"], "gemini": g["esperada"]} for o, g in cambia],
           "condiciones": filas, "por_cq": por_cq}
    (DATOS / f"sensibilidad_{part}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\n-> {DATOS / f'sensibilidad_{part}.json'}")


if __name__ == "__main__":
    main()
