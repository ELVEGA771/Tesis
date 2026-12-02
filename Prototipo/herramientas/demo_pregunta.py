"""Demostracion en vivo de los bloques 2 y 3: una pregunta del protocolo, paso a paso, en cada condicion.

    python demo_pregunta.py --listar                       # ejemplos por tipo de pregunta (y quien acerto)
    python demo_pregunta.py --id CQ5-012                   # grafo (zep) y RAG sobre esa pregunta
    python demo_pregunta.py --id CQ5-012 --condiciones zep rag rag_repo --lineas 60
    python demo_pregunta.py --pregunta "Which ADR superseded ... ?" --cq CQ5   # pregunta libre (sin esperada)

Para cada condicion muestra: (1) el contexto que se le entrega al modelo, (2) la respuesta JSON de
Qwen3-4B, (3) la puntuacion con la misma acierto() de comparar.py y (4) la respuesta oficial guardada
en la corrida de prueba, para que se vea que coincide (temperatura 0, semilla fija: bloque 4).

SOLO LEE: no escribe en datos/respuestas, asi que no toca los resultados congelados.
Requiere Ollama en marcha con qwen3:4b-instruct.
"""
from __future__ import annotations

import argparse
import json
import textwrap
import time
from collections import defaultdict

import comparar
from comun import DATOS

NOMBRES = {"CQ3": "Estado actual", "CQ7": "Estado en una fecha", "CQ2": "Alternativas consideradas",
           "CQ5": "Que ADR reemplazo a otro", "CQ5P": "B reemplaza a A?", "CQ8": "Decision vigente sobre un tema"}
BLOQUE = {"CQ3": 2, "CQ7": 2, "CQ2": 2, "CQ5": 3, "CQ5P": 3, "CQ8": 3}


def preguntas():
    return {q["id"]: q for q in map(json.loads, open(DATOS / "consultas_protocolo.jsonl", encoding="utf-8"))}


def oficiales(part, cond):
    f = DATOS / "respuestas" / f"{part}_{cond}.jsonl"
    return {r["id"]: r for r in map(json.loads, open(f, encoding="utf-8"))} if f.exists() else {}


def listar(part):
    qs = [q for q in preguntas().values() if q["particion"] == part]
    of = {c: oficiales(part, c) for c in ("zep", "rag")}
    grupos = defaultdict(list)
    for q in qs:
        grupos[(BLOQUE[q["cq"]], q["cq"], q["abstencion"])].append(q)
    for (b, cq, ab), g in sorted(grupos.items()):
        print(f"\n== Bloque {b} · {NOMBRES[cq]}{' (abstencion)' if ab else ''} · {len(g)} preguntas")
        casos = {"solo grafo acierta": [], "solo RAG acierta": [], "ambos aciertan": []}
        for q in g:
            z = comparar.acierto(q, of["zep"].get(q["id"], {}).get("respuesta"))
            r = comparar.acierto(q, of["rag"].get(q["id"], {}).get("respuesta"))
            k = "solo grafo acierta" if z and not r else "solo RAG acierta" if r and not z else "ambos aciertan" if z else None
            if k:
                casos[k].append(q)
        for k, v in casos.items():
            if v:
                print(f"   {k:<19} ({len(v):>2}): {v[0]['id']:<9} {v[0]['pregunta'][:95]}")


def mostrar(titulo, texto, lineas):
    print(f"\n  {titulo}")
    ls = texto.splitlines()
    for l in ls[:lineas]:
        print("   │ " + l[:160])
    if len(ls) > lineas:
        print(f"   │ ... ({len(ls) - lineas} lineas mas; usa --lineas para ver mas)")


def demo(q, part, conds, lineas):
    print("=" * 110)
    print(f"PREGUNTA {q.get('id', '(libre)')} · {NOMBRES.get(q['cq'], q['cq'])}"
          + (f" · bloque {BLOQUE[q['cq']]}" if q["cq"] in BLOQUE else ""))
    print(textwrap.fill(q["pregunta"], 108, initial_indent="  ", subsequent_indent="  "))
    if "esperada" in q:
        print(f"  Respuesta esperada (gold): {q['esperada']}    ADR de respaldo: {q.get('respaldo')}")
    print(f"  Formato pedido al modelo: {comparar.FORMATO[q['cq']]}")
    for cond in conds:
        print("\n" + "-" * 110 + f"\nCONDICION {cond.upper()}")
        t0 = time.perf_counter()
        ctx, usados, comparados = comparar.CONTEXTO[cond](q["pregunta"], part)
        t_rec = time.perf_counter() - t0
        print(f"  (1) recuperacion: {t_rec:.2f} s · {comparar.n_tokens(ctx)} tokens de contexto "
              f"(presupuesto {comparar.B}) · candidatos comparados: {comparados}")
        mostrar("contexto entregado al modelo:", ctx, lineas)
        out, t_gen, _, _ = comparar.responder(q["pregunta"], q["cq"], ctx)
        print(f"\n  (2) respuesta de Qwen3-4B ({t_gen:.1f} s): {json.dumps(out, ensure_ascii=False)}")
        if "esperada" in q:
            ok = comparar.acierto(q, out.get("answer"))
            print(f"  (3) puntuacion: {'ACIERTO' if ok else 'FALLO'}  (esperada {q['esperada']})")
            r = oficiales(part, cond).get(q.get("id"))
            if r:
                igual = r["respuesta"] == out.get("answer")
                print(f"  (4) respuesta oficial guardada: {json.dumps(r['respuesta'], ensure_ascii=False)}"
                      f"  -> {'identica' if igual else 'DISTINTA'} a la de ahora")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="prueba")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--id")
    ap.add_argument("--pregunta", help="pregunta libre (se puntua solo si es del protocolo)")
    ap.add_argument("--cq", default="CQ5", choices=list(comparar.FORMATO), help="formato para --pregunta")
    ap.add_argument("--condiciones", nargs="+", default=["zep", "rag"], choices=list(comparar.CONTEXTO))
    ap.add_argument("--lineas", type=int, default=25, help="lineas del contexto que se muestran")
    a = ap.parse_args()
    if a.listar:
        return listar(a.particion)
    if a.id:
        q = preguntas()[a.id]
    elif a.pregunta:
        q = {"pregunta": a.pregunta, "cq": a.cq}
    else:
        ap.error("usa --listar, --id o --pregunta")
    demo(q, a.particion, a.condiciones, a.lineas)


if __name__ == "__main__":
    main()
