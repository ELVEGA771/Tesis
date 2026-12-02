"""Bloque 4 - reproducibilidad: cada consulta se responde N veces (temperatura 0, semilla fija).

    python bloque4.py --particion desarrollo --condicion zep
    python bloque4.py --particion prueba --condicion rag --consultas juicio
    python bloque4.py --particion prueba --resumen

Planificacion: «cada consulta 5 veces con temperatura cero y semilla fija; proporcion de consultas con
respuesta identica entre ejecuciones». Se reportan las dos medidas de Atil et al. (Non-determinism of
"deterministic" LLM settings), ya citado en la tesis:
  TARr@N   total agreement rate, raw: las N salidas del modelo son identicas caracter a caracter;
  TARa@N   total agreement rate, answer: las N respuestas interpretadas (campo "answer") son iguales.
Ademas:
  contexto   consultas cuyo contexto recuperado fue identico las N veces (la recuperacion tambien se repite);
  veredicto  consultas cuyo acierto/fallo no cambio entre repeticiones (solo consultas del protocolo);
  coseno     en las respuestas de texto libre (porque y juicio), coseno minimo entre pares de repeticiones:
             dos corridas pueden decir lo mismo con otras palabras (parte de criterio del bloque).
Cada repeticion repite la recuperacion y la generacion completas, con las mismas OPCIONES de comun.py
(temperature 0, seed 42). No usa las respuestas de comparar.py: guarda las suyas, con la salida cruda,
en datos/respuestas/b4_<particion>_<condicion><sufijo>.jsonl. Reanudable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
import urllib.request
from collections import defaultdict
from itertools import combinations

import comparar
from comun import DATOS, MODELO, OLLAMA, OPCIONES

comparar.CONSULTAS.setdefault("juicio", ("consultas_juicio.jsonl", "_juicio"))
comparar.FORMATO.setdefault("CQK", "\"answer\" is a list with the statements from the context that answer the question, "
                                   "quoted literally, one statement per item.")   # igual que preguntas_juicio.py
N = 5


def crudo(pregunta, cq, ctx):
    """Igual que comparar.responder, pero devuelve tambien el texto crudo del modelo."""
    cuerpo = {"model": MODELO, "stream": False, "options": OPCIONES, "format": "json", "messages": [
        {"role": "system", "content": comparar.SISTEMA},
        {"role": "user", "content": f"Context:\n{ctx}\n\nQuestion: {pregunta}\n{comparar.FORMATO[cq]}"}]}
    req = urllib.request.Request(OLLAMA, json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        txt = json.load(r)["message"]["content"]
    m = re.search(r"\{.*\}", txt, re.S)
    try:
        out = json.loads(m.group(0) if m else txt)
    except json.JSONDecodeError:
        out = {"answer": txt}
    return txt, (out.get("answer") if isinstance(out, dict) else out)


def fichero(part, cond, consultas):
    return DATOS / "respuestas" / f"b4_{part}_{cond}{comparar.CONSULTAS[consultas][1]}.jsonl"


def correr(part, cond, consultas, n, limite):
    qs = [q for q in map(json.loads, open(DATOS / comparar.CONSULTAS[consultas][0], encoding="utf-8"))
          if q["particion"] == part][:limite]
    f = fichero(part, cond, consultas)
    hechas = {(r["id"], r["rep"]) for r in map(json.loads, open(f, encoding="utf-8"))} if f.exists() else set()
    comparar.CONTEXTO[cond]("warm-up", part)
    for q in qs:
        for rep in range(1, n + 1):
            if (q["id"], rep) in hechas:
                continue
            t0 = time.perf_counter()
            ctx = comparar.CONTEXTO[cond](q["pregunta"], part)[0]
            txt, ans = crudo(q["pregunta"], q["cq"], ctx)
            fila = {"id": q["id"], "rep": rep, "cq": q["cq"], "abstencion": q["abstencion"], "condicion": cond,
                    "contexto_sha": hashlib.sha256(ctx.encode()).hexdigest()[:16], "crudo": txt, "respuesta": ans,
                    "seg": round(time.perf_counter() - t0, 3)}
            if consultas == "protocolo":
                fila["acierto"] = bool(comparar.acierto(q, ans))
            with open(f, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(fila, ensure_ascii=False) + "\n")
        print(f"{cond} {q['id']} x{n}", flush=True)


def _frases(ans):
    if isinstance(ans, dict):
        ans = ans.get("reasons") or []
    if isinstance(ans, str):
        ans = [ans]
    return [str(x) for x in ans or [] if str(x).strip()]


def resumen(part, n):
    print("| Consultas | Condicion | Grupo | consultas | contexto identico | TARr | TARa | veredicto estable | coseno minimo (media) |")
    print("|---|---|---|---|---|---|---|---|---|")
    for consultas in comparar.CONSULTAS:
        for cond in comparar.CONTEXTO:
            f = fichero(part, cond, consultas)
            if not f.exists():
                continue
            por_id = defaultdict(dict)
            for r in map(json.loads, open(f, encoding="utf-8")):
                por_id[r["id"]][r["rep"]] = r
            completas = {i: [d[k] for k in sorted(d)] for i, d in por_id.items() if len(d) >= n}
            grupos = defaultdict(list)
            for i, rs in completas.items():
                grupos[rs[0]["cq"] + (" abst." if rs[0]["abstencion"] else "")].append(rs)
                grupos["TODAS"].append(rs)
            for g, lista in sorted(grupos.items(), key=lambda kv: (kv[0] == "TODAS", kv[0])):
                igual = lambda k: sum(len({json.dumps(r[k], sort_keys=True, ensure_ascii=False) for r in rs}) == 1 for rs in lista)  # noqa: E731
                ver = f"{igual('acierto')}/{len(lista)}" if "acierto" in lista[0][0] else "–"
                cos = "–"
                if consultas != "protocolo":
                    from puntuar_porque_semantico import vec
                    mins = []
                    for rs in lista:
                        textos = [" ".join(_frases(r["respuesta"])) or "(empty)" for r in rs]
                        v = vec(textos)
                        mins.append(min(float(v[a] @ v[b]) for a, b in combinations(range(len(rs)), 2)))
                    cos = f"{sum(mins) / len(mins):.3f}"
                print(f"| {consultas} | {cond} | {g} | {len(lista)} | {igual('contexto_sha')}/{len(lista)} | {igual('crudo')}/{len(lista)} "
                      f"= {igual('crudo') / len(lista):.2f} | {igual('respuesta')}/{len(lista)} = {igual('respuesta') / len(lista):.2f} | {ver} | {cos} |")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="desarrollo")
    ap.add_argument("--condicion", choices=list(comparar.CONTEXTO))
    ap.add_argument("--consultas", choices=list(comparar.CONSULTAS), default="protocolo")
    ap.add_argument("--repeticiones", type=int, default=N)
    ap.add_argument("--limite", type=int)
    ap.add_argument("--resumen", action="store_true")
    a = ap.parse_args()
    if not a.resumen:
        correr(a.particion, a.condicion, a.consultas, a.repeticiones, a.limite)
    resumen(a.particion, a.repeticiones)


if __name__ == "__main__":
    main()
