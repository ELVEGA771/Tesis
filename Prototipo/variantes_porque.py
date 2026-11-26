"""Preguntas de porque con localizacion: las MISMAS preguntas CQJ en tres niveles.

    python variantes_porque.py --generar
    python variantes_porque.py --particion desarrollo            # corre lo que falte y resume
    python variantes_porque.py --particion desarrollo --resumen

  porque        Why was "X" chosen over "Y"?                                   (original, sin localizar)
  porque_repo   In the <repo> repository, why was "X" chosen over "Y"?
  porque_adr    In the ADR "<titulo>" (<fichero>) in the <repo> repository, why was "X" chosen over "Y"?

La localizacion se redacta igual que en las consultas del protocolo (CQ8 y CQ2). La respuesta
esperada, las razones del gold y el identificador (CQJ-nnn) no cambian: solo cambia cuanto se le
dice al sistema sobre DONDE buscar. Sirve para separar dos fallos: no encontrar el ADR (mejora al
localizar) y no tener las razones en la representacion (no mejora aunque se nombre el ADR).

No modifica comparar.py ni recuperar_zep.py (congelados el 2026-11-15): registra las dos variantes
en comparar.CONSULTAS al ejecutarse. Anadido despues del congelamiento, motivado por la traza de
CQJ-010 en desarrollo.
"""
from __future__ import annotations

import argparse
import json
import statistics as st
import sys

import comparar
from comun import CORPUS, DATOS
from puntuar_porque_semantico import blanda, razones

sys.path.insert(0, str(CORPUS / "anotacion"))
from csv_a_grafo import adr_id  # noqa: E402

VARIANTES = {"porque": ("consultas_porque.jsonl", "_porque"),
             "porque_repo": ("consultas_porque_repo.jsonl", "_porque_repo"),
             "porque_adr": ("consultas_porque_adr.jsonl", "_porque_adr")}
comparar.CONSULTAS.update(VARIANTES)
CONDICIONES = ("zep", "rag", "rag_repo")


def generar():
    gold = json.load(open(CORPUS / "anotacion" / "gold_anotado.json", encoding="utf-8"))
    titulo = {n["id"]: n.get("title", "") for n in gold["nodes"]}
    qs = [json.loads(l) for l in open(DATOS / "consultas_porque.jsonl", encoding="utf-8")]
    for nombre, pref in (("porque_repo", lambda q: f"In the {q['repo']} repository, w"),
                         ("porque_adr", lambda q: f"In the ADR \"{titulo[adr_id(q['repo'], q['respaldo'][0])]}\" "
                                                  f"({q['respaldo'][0]}) in the {q['repo']} repository, w")):
        with open(DATOS / VARIANTES[nombre][0], "w", encoding="utf-8") as fh:
            for q in qs:
                assert q["pregunta"].startswith("Why was ")
                fh.write(json.dumps({**q, "pregunta": pref(q) + q["pregunta"][1:], "variante": nombre}, ensure_ascii=False) + "\n")
        print(f"{len(qs)} consultas -> {DATOS / VARIANTES[nombre][0]}")


def resumen(part):
    print("| Preguntas | Condicion | n | ADR en contexto | razones en contexto | elegida | razones citadas | R coseno |")
    print("|---|---|---|---|---|---|---|---|")
    for nombre, (fichero, sufijo) in VARIANTES.items():
        qs = {q["id"]: q for q in map(json.loads, open(DATOS / fichero, encoding="utf-8"))}
        for cond in CONDICIONES:
            f = DATOS / "respuestas" / f"{part}_{cond}{sufijo}.jsonl"
            if not f.exists():
                continue
            rs = list({r["id"]: r for r in map(json.loads, open(f, encoding="utf-8"))
                       if r["id"] in qs and r.get("pregunta") == qs[r["id"]]["pregunta"]}.values())
            cos = [blanda(razones(r["respuesta"]), [comparar._limpia(g) for g in qs[r["id"]]["razones"]])[1] for r in rs]
            print(f"| {nombre} | {cond} | {len(rs)} | {sum(r['respaldo_en_contexto'] for r in rs)}/{len(rs)} "
                  f"| {st.mean(r['cobertura_razones'] for r in rs):.2f} | {sum(r['acierto'] for r in rs)}/{len(rs)} "
                  f"| {st.mean(r['razones_cubiertas'] for r in rs):.2f} | {st.mean(cos):.2f} |")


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
            for nombre in ("porque_repo", "porque_adr"):
                for cond in CONDICIONES:
                    comparar.correr(a.particion, cond, None, nombre)
        resumen(a.particion)


if __name__ == "__main__":
    main()
