"""OBS-5 del tutor: cuantos casos excluye la regla temporal y como se comportan por separado.

    python analisis_fechas_excluidas.py --particion prueba > registros/obs5_fechas_excluidas_prueba.md

No llama al modelo: lee evidencia_temporal.csv, fechas_git.csv, las consultas del protocolo y las
respuestas ya guardadas por comparar.py. Reporta:
  1. pares de reemplazo por nivel de evidencia (E1, E2, sin evidencia) y cuales generan consultas CQ7;
  2. la ventana entre el registro del ADR nuevo y el commit del enlace (E1), que las fechas de CQ7 evitan;
  3. que dicen las fechas escritas en el texto de los pares sin evidencia de git;
  4. exactitud de cada condicion en las consultas SIN fecha (CQ3, CQ5, CQ5P, CQ8) que tocan un par excluido,
     frente a las que tocan un par con evidencia: el grupo excluido estudiado por separado.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date
from statistics import median

import comparar
from comun import DATOS, TESIS

CORPUS = TESIS / "Extraccion_ADR" / "corpus_tesis"
CONDICIONES = ["zep", "rag", "rag_repo", "grafo", "jerarquico"]


def leer(nombre):
    return list(csv.DictReader(open(CORPUS / nombre, encoding="utf-8")))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="prueba")
    part = ap.parse_args().particion

    pares = leer("evidencia_temporal.csv")
    fechas = {(r["repo"], r["filename"]): r for r in leer("fechas_git.csv")}
    particion = {(r["repo"], r["filename"]): r for r in leer("particion.csv")}
    qs = [q for q in map(json.loads, open(DATOS / "consultas_protocolo.jsonl", encoding="utf-8")) if q["particion"] == part]

    print(f"# OBS-5 · casos que excluye la regla temporal · particion {part}\n")
    print("## 1. Pares de reemplazo por nivel de evidencia\n")
    print("| Ambito | pares | E1 | E2 | sin evidencia (mismo commit) |")
    print("|---|---|---|---|---|")
    c = Counter(p["nivel"] for p in pares)
    print(f"| corpus (140 ADR) | {len(pares)} | {c['E1']} | {c['E2']} | {c['sin_evidencia']} |")
    de_part = [p for p in pares if particion[(p["repo"], p["adr_reemplazado"])]["particion"] == part]
    c = Counter(p["nivel"] for p in de_part)
    print(f"| particion {part} | {len(de_part)} | {c['E1']} | {c['E2']} | {c['sin_evidencia']} |")
    anot = [p for p in de_part if particion[(p["repo"], p["adr_reemplazado"])]["anotado"] == "True"
            and particion[(p["repo"], p["adr_nuevo"])]["anotado"] == "True"]
    c = Counter(p["nivel"] for p in anot)
    print(f"| {part}, los dos ADR anotados | {len(anot)} | {c['E1']} | {c['E2']} | {c['sin_evidencia']} |")
    con_cq7 = {(q["repo"], q["respaldo"][0]) for q in qs if q["cq"] == "CQ7"}
    print(f"\nPares con consultas CQ7 en {part}: {len(con_cq7)} "
          f"({sum(q['cq'] == 'CQ7' for q in qs)} consultas). "
          f"Pares anotados sin CQ7: {len(anot) - len(con_cq7)}.\n")

    print("## 2. Ventana entre el registro del ADR nuevo y el commit del enlace (pares E1)\n")
    dias = []
    for p in pares:
        if p["nivel"] != "E1":
            continue
        nuevo = date.fromisoformat(fechas[(p["repo"], p["adr_nuevo"])]["fecha_registro"])
        dias.append((abs((date.fromisoformat(p["fecha_reemplazo"]) - nuevo).days), p))
    con = [d for d, _ in dias if d > 0]
    print(f"Pares E1: {len(dias)}. Con ventana de 0 dias: {len(dias) - len(con)}. Con ventana > 0: {len(con)}"
          + (f" (mediana {median(con):.0f} dias, maximo {max(con)})." if con else "."))
    print("\n| Repositorio | reemplazado → nuevo | registro del nuevo | commit del enlace | dias |")
    print("|---|---|---|---|---|")
    for d, p in sorted(dias, key=lambda x: -x[0]):
        if d:
            print(f"| {p['repo']} | {p['adr_reemplazado']} → {p['adr_nuevo']} | "
                  f"{fechas[(p['repo'], p['adr_nuevo'])]['fecha_registro']} | {p['fecha_reemplazo']} | {d} |")

    print("\n## 3. Pares sin evidencia de git: que dicen las fechas del texto\n")
    print("| Repositorio | reemplazado → nuevo | particion | registro (ambos) | fecha en el texto: viejo / nuevo | orden por el texto |")
    print("|---|---|---|---|---|---|")
    excluidos = [p for p in pares if p["nivel"] == "sin_evidencia"]
    for p in excluidos:
        a, b = fechas[(p["repo"], p["adr_reemplazado"])], fechas[(p["repo"], p["adr_nuevo"])]
        ta, tb = a["fecha_texto"], b["fecha_texto"]
        orden = "sin fecha en el texto" if not (ta and tb) else ("coherente" if ta < tb else "igual" if ta == tb else "invertido")
        print(f"| {p['repo']} | {p['adr_reemplazado']} → {p['adr_nuevo']} | {particion[(p['repo'], p['adr_reemplazado'])]['particion']} | "
              f"{a['fecha_registro']} / {b['fecha_registro']} | {ta or '–'} / {tb or '–'} | {orden} |")

    print("\n## 4. El grupo excluido, estudiado con las consultas sin fecha\n")
    print("Consultas CQ3, CQ5, CQ5P y CQ8 cuyo respaldo incluye un ADR de un par; «excluido» = par sin evidencia "
          "temporal (sin CQ7), «con evidencia» = par E1 o E2.\n")
    grupo = {}
    for p in pares:
        for f in (p["adr_reemplazado"], p["adr_nuevo"]):
            clave = (p["repo"], f)
            g = "excluido" if p["nivel"] == "sin_evidencia" else "con evidencia"
            grupo[clave] = "excluido" if "excluido" in (g, grupo.get(clave)) else g
    de = {}
    for q in qs:
        if q["cq"] in ("CQ3", "CQ5", "CQ5P", "CQ8"):
            gs = {grupo[(q["repo"], f)] for f in q["respaldo"] if (q["repo"], f) in grupo}
            if gs:
                de[q["id"]] = "excluido" if "excluido" in gs else "con evidencia"
    print("| Condicion | par excluido: aciertos | par con evidencia: aciertos |")
    print("|---|---|---|")
    porq = {q["id"]: q for q in qs}
    for cond in CONDICIONES:
        f = DATOS / "respuestas" / f"{part}_{cond}.jsonl"
        if not f.exists():
            continue
        ac = defaultdict(lambda: [0, 0])
        for r in map(json.loads, open(f, encoding="utf-8")):
            if r["id"] in de:
                ac[de[r["id"]]][0] += bool(comparar.acierto(porq[r["id"]], r["respuesta"]))
                ac[de[r["id"]]][1] += 1
        fmt = lambda g: f"{ac[g][0]}/{ac[g][1]} = {ac[g][0] / ac[g][1]:.2f}" if ac[g][1] else "–"  # noqa: E731
        print(f"| {cond} | {fmt('excluido')} | {fmt('con evidencia')} |")
    print("\nPor tipo de consulta (grupo excluido):\n")
    print("| Condicion | " + " | ".join(("CQ3", "CQ5", "CQ5P", "CQ8")) + " |")
    print("|---|---|---|---|---|")
    for cond in CONDICIONES:
        f = DATOS / "respuestas" / f"{part}_{cond}.jsonl"
        if not f.exists():
            continue
        ac = defaultdict(lambda: [0, 0])
        for r in map(json.loads, open(f, encoding="utf-8")):
            if de.get(r["id"]) == "excluido":
                ac[r["cq"]][0] += bool(comparar.acierto(porq[r["id"]], r["respuesta"]))
                ac[r["cq"]][1] += 1
        print(f"| {cond} | " + " | ".join(f"{ac[k][0]}/{ac[k][1]}" for k in ("CQ3", "CQ5", "CQ5P", "CQ8")) + " |")


if __name__ == "__main__":
    main()
