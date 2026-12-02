"""Preguntas de juicio (CQK): lo interpretativo de un ADR, categoria por categoria (CQ9-17 del esquema).

    python preguntas_juicio.py --generar                 -> datos/consultas_juicio.jsonl
    python preguntas_juicio.py --particion desarrollo    # corre lo que falte (zep, rag, rag_repo) y resume
    python preguntas_juicio.py --particion desarrollo --resumen

Una pregunta por ADR anotado y por categoria que el gold tenga anotada (sin preguntas de abstencion):
  bloque 2  problema         What problem does <ADR> address?
            criterios        Which decision drivers (criteria) guided the decision in <ADR>?
            justificacion    Why was the decision in <ADR> made?
            cons_positivas   What positive consequences does the decision in <ADR> have?
            cons_negativas   What negative consequences does the decision in <ADR> have?
            pros             In <ADR>, what are the arguments in favor of the option "X"?
            contras          In <ADR>, what are the arguments against the option "X"?
  bloque 3  reemplazo        Why did <ADR B> supersede <ADR A>?   (contexto, problema y justificacion de B)
<ADR> se redacta como en el protocolo: the ADR "<titulo>" (<fichero>) in the <repo> repository.

Referencia = las evidencias de esa categoria en el gold congelado ("razones"). "contrarias" = las de
polaridad opuesta en el mismo ADR (consecuencias) o la misma alternativa (argumentos): si la respuesta
las cita, confundio la polaridad. Puntuacion, desde las respuestas guardadas y sin modelo generativo:
  en contexto   fraccion de la referencia presente en el contexto (comparar.cobertura);
  R cita        fraccion de la referencia que la respuesta cita (anclar en los dos sentidos);
  P cita        fraccion de frases de la respuesta que citan alguna frase de la referencia;
  P/R coseno    emparejamiento voraz por coseno (bge-base-en-v1.5), sin umbral;
  polaridad     fraccion de frases de la respuesta que citan una frase contraria (menos es mejor).
La referencia es el criterio del anotador: se interpreta junto al techo de Gemini del bloque 1
(problema 0.10, justificacion 0.71, polaridad kappa 0.71). El coseno no distingue negaciones (OBS-4).

No modifica comparar.py ni recuperar_zep.py (congelados el 2026-11-15): registra el formato de
respuesta y el fichero de consultas al ejecutarse.
"""
from __future__ import annotations

import argparse
import json
import statistics as st
import sys
from collections import defaultdict
from functools import lru_cache

import comparar
from comun import DATOS, TESIS, particion
from puntuar_porque_semantico import blanda
from respuestas_esperadas import GOLD, _desc, _f, _repo, anotados, nombre_corto

sys.path.insert(0, str(TESIS / "Ontologia" / "outputs" / "esquema_v1_1"))
import consultas as C  # noqa: E402

comparar.CONSULTAS["juicio"] = ("consultas_juicio.jsonl", "_juicio")
comparar.FORMATO["CQK"] = ("\"answer\" is a list with the statements from the context that answer the question, "
                           "quoted literally, one statement per item.")
CONDICIONES = ("zep", "rag", "rag_repo")
TIPOS = ("problema", "criterios", "justificacion", "cons_positivas", "cons_negativas", "pros", "contras", "reemplazo")


def generar():
    G = C.cargar(GOLD)
    part = particion()
    ev = lambda ns, tipo=None: [G.nodes[n]["evidenceText"] for n in ns  # noqa: E731
                                if G.nodes[n].get("evidenceText") and (tipo is None or G.nodes[n].get("type") == tipo)]
    out = []

    def q(a, bloque, tipo, pregunta, razones, contrarias=(), respaldo=None):
        if razones:
            out.append({"id": f"CQK-{len(out) + 1:03d}", "particion": part[f"{_repo(G, a)}|{_f(G, a)}"], "bloque": bloque,
                        "cq": "CQK", "tipo": tipo, "pregunta": pregunta, "esperada": f"{len(razones)} statements",
                        "respaldo": respaldo or [_f(G, a)], "repo": _repo(G, a), "abstencion": False,
                        "razones": razones, "contrarias": list(contrarias)})

    for a in anotados(G):
        d = _desc(G, a)
        D = d[0].upper() + d[1:]
        cons = C._out(G, a, "hasConsequenceStatement")
        pos, neg = ev(cons, "PositiveConsequenceStatement"), ev(cons, "NegativeConsequenceStatement")
        q(a, 2, "problema", f"What problem does {d} address?", ev(C._out(G, a, "hasProblemStatement")))
        q(a, 2, "criterios", f"Which decision drivers (criteria) guided the decision in {d}?",
          ev(C._out(G, a, "hasDecisionDriverStatement")))
        q(a, 2, "justificacion", f"Why was the decision in {d} made?", ev(C._out(G, a, "hasJustificationStatement")))
        q(a, 2, "cons_positivas", f"What positive consequences does the decision in {d} have?", pos, neg)
        q(a, 2, "cons_negativas", f"What negative consequences does the decision in {d} have?", neg, pos)
        for alt in C._out(G, a, "considersAlternative"):
            args = C._out(G, alt, "argumentAlternative")
            pro, con = ev(args, "ProArgumentStatement"), ev(args, "ConArgumentStatement")
            nombre = nombre_corto(G.nodes[alt]["alternativeName"])
            q(a, 2, "pros", f"In {d}, what are the arguments in favor of the option \"{nombre}\"?", pro, con)
            q(a, 2, "contras", f"In {d}, what are the arguments against the option \"{nombre}\"?", con, pro)
    con_decision = set(anotados(G))
    for nuevo, viejo in sorted(set(C._declaraciones(G, "reltype_supersedes"))):
        if nuevo in con_decision and viejo in con_decision:
            d = _desc(G, nuevo)
            q(nuevo, 3, "reemplazo", f"Why did {d} supersede the ADR \"{G.nodes[viejo].get('title') or _f(G, viejo)}\" ({_f(G, viejo)})?",
              ev(C._out(G, nuevo, "hasContextStatement")) + ev(C._out(G, nuevo, "hasProblemStatement"))
              + ev(C._out(G, nuevo, "hasJustificationStatement")), respaldo=[_f(G, nuevo), _f(G, viejo)])
    with open(DATOS / "consultas_juicio.jsonl", "w", encoding="utf-8") as fh:
        for x in out:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
    for p in ("desarrollo", "prueba"):
        n = defaultdict(int)
        for x in out:
            n[x["tipo"]] += x["particion"] == p
        print(f"{p}: {sum(n.values())} preguntas · " + ", ".join(f"{t} {n[t]}" for t in TIPOS))


def frases(ans):
    if isinstance(ans, dict):
        ans = ans.get("reasons") or ans.get("statements") or list(ans.values())
    if isinstance(ans, str):
        ans = [] if ans.strip().lower() in ("none", "unknown", "") else [ans]
    return [x for x in (comparar._limpia(s) for s in ans or [] if isinstance(s, str)) if x and x.lower() not in ("none", "unknown")]


@lru_cache(maxsize=None)
def cita(a, b):
    """¿Una frase cita a la otra? (anclar en los dos sentidos). Con cache: la misma pareja se consulta varias
    veces y anclar es lento con frases largas; no cambia ningun resultado (anadido el 2026-11-16)."""
    from pipeline import anclar
    return bool(anclar(a, b)[0] or anclar(b, a)[0])


def puntuar(q, ans):
    rs, gold = frases(ans), [comparar._limpia(g) for g in q["razones"]]
    contra = [comparar._limpia(g) for g in q.get("contrarias", [])]
    pc, rc = blanda(rs, gold)
    return {"n": len(rs), "R_cita": sum(any(cita(g, r) for r in rs) for g in gold) / len(gold),
            "P_cita": sum(any(cita(g, r) for g in gold) for r in rs) / len(rs) if rs else None,
            "P_cos": pc if rs else None, "R_cos": rc,
            "polaridad": sum(any(cita(g, r) for g in contra) and not any(cita(g, r) for g in gold) for r in rs) / len(rs)
            if rs and contra else None}


def resumen(part):
    qs = {q["id"]: q for q in map(json.loads, open(DATOS / "consultas_juicio.jsonl", encoding="utf-8"))}
    media = lambda xs: f"{st.mean(xs):.2f}" if xs else "–"  # noqa: E731
    print("| Tipo | Condicion | n | sin respuesta | en contexto | R cita | P cita | R coseno | P coseno | polaridad confundida |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for tipo in (*TIPOS, "TODAS"):
        for cond in CONDICIONES:
            f = DATOS / "respuestas" / f"{part}_{cond}_juicio.jsonl"
            if not f.exists():
                continue
            rs = [r for r in {r["id"]: r for r in map(json.loads, open(f, encoding="utf-8"))
                              if r["id"] in qs and r.get("pregunta") == qs[r["id"]]["pregunta"]}.values()
                  if tipo == "TODAS" or qs[r["id"]]["tipo"] == tipo]
            if not rs:
                continue
            p = [puntuar(qs[r["id"]], r["respuesta"]) for r in rs]
            col = lambda k: [x[k] for x in p if x[k] is not None]  # noqa: E731
            print(f"| {tipo} | {cond} | {len(rs)} | {sum(x['n'] == 0 for x in p)} | {media([r['cobertura_razones'] for r in rs])} "
                  f"| {media(col('R_cita'))} | {media(col('P_cita'))} | {media(col('R_cos'))} | {media(col('P_cos'))} | {media(col('polaridad'))} |")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--generar", action="store_true")
    ap.add_argument("--particion")
    ap.add_argument("--resumen", action="store_true")
    a = ap.parse_args()
    if a.generar:
        generar()
    if a.particion:
        if not a.resumen:
            for cond in CONDICIONES:
                comparar.correr(a.particion, cond, None, "juicio")
        resumen(a.particion)


if __name__ == "__main__":
    main()
