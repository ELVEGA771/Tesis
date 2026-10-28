"""Conjunto de consultas del protocolo (A4): las CQ de los bloques 2 y 3 aplicadas al gold congelado.

    python respuestas_esperadas.py            -> datos/consultas_protocolo.jsonl
    python respuestas_esperadas.py --porque   -> datos/consultas_porque.jsonl (bloque 4, ver generar_porque)

Cada linea: id, particion, bloque, cq, pregunta (en ingles, como los ADR), respuesta
esperada normalizada, ADR que la respaldan (trazabilidad) y si es de abstencion.

  bloque 2 · CQ3  estado actual de un ADR                          -> estado normalizado
  bloque 2 · CQ7  estado de un ADR en una fecha F                  -> accepted / superseded / not_existing
                  El instante del reemplazo t(A->B) sale de la regla temporal (O1):
                  evidencia_temporal.csv (E1, commit del enlace; si no, E2, creacion de B). Las
                  fechas se eligen fuera de la ventana entre la creacion de B y el enlace, para que
                  la respuesta no dependa de cual de las dos se tome: punto medio entre el registro
                  de A y el primero de los dos (accepted), el ultimo de los dos + 30 dias
                  (superseded) y el registro de A - 30 dias (not_existing, abstencion). Los pares
                  sin E1 ni E2 (importados en el mismo commit) no generan preguntas.
  bloque 2 · CQ2  alternativas consideradas en un ADR              -> lista de nombres, o none
                  (P/R/F1 sobre conjuntos; none = el ADR no lista opciones, abstencion)
  bloque 3 · CQ5  que ADR reemplazo a X                            -> fichero(s) del nuevo, o none
  bloque 3 · CQ5P ¿B reemplaza a A? para un par de ADR             -> yes / no (F1 de la deteccion)
                  positivos: los pares de reemplazo del gold; negativos: el mismo par al reves y un
                  par del mismo repositorio sin relacion
  bloque 3 · CQ8  decision vigente sobre un tema con cadena        -> fichero(s) vigente(s)

Las preguntas de abstencion (CQ5 sobre un ADR que nadie reemplaza, CQ7 antes de
que el ADR existiera) miden si la condicion inventa una respuesta.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from datetime import date, timedelta

from comun import CORPUS, DATOS, TESIS, particion

sys.path.insert(0, str(TESIS / "Ontologia" / "outputs" / "esquema_v1_1"))
import consultas as C  # noqa: E402

GOLD = CORPUS / "anotacion" / "gold_anotado.json"
EVIDENCIA = CORPUS / "evidencia_temporal.csv"     # Extraccion_ADR/corpus_tesis/evidencia_temporal.py


def instantes():
    """{(repo, reemplazado, nuevo): fecha t(A->B) de la regla temporal}; solo pares con E1 o E2."""
    return {(r["repo"], r["adr_reemplazado"], r["adr_nuevo"]): r["fecha_reemplazo"]
            for r in csv.DictReader(open(EVIDENCIA, encoding="utf-8")) if r["nivel"] in ("E1", "E2")}


def anotados(G):
    """ADR anotados del gold. csv_a_grafo crea un nodo vacio para el ADR destino de una relacion
    aunque no este en la hoja (p. ej. pepr 0013-soak-testing, citado por 0011); ese no cuenta.
    Mismo criterio que evaluar_b1: tener decision anotada."""
    return [a for a in C.adrs(G) if C._out(G, a, "hasDecisionStatement")]


def _repo(G, a):
    r = C._out(G, a, "belongsToRepository")
    return G.nodes[r[0]]["repositoryName"] if r else None


def _f(G, a):
    return G.nodes[a]["fileName"]


def _desc(G, a):
    return f"the ADR \"{G.nodes[a].get('title') or _f(G, a)}\" ({_f(G, a)}) in the {_repo(G, a)} repository"


def _dias(d, n):
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


def generar(G):
    part = particion()
    sup = C.cq5_reemplazos(G)
    reemplazos = {}
    for p in sup:
        reemplazos.setdefault(p["reemplazado"], []).append(p["nuevo"])
    out = []

    def q(a, bloque, cq, pregunta, esperada, respaldo, abstencion=False):
        out.append({"id": f"{cq}-{len(out) + 1:03d}", "particion": part[f"{_repo(G, a)}|{_f(G, a)}"],
                    "bloque": bloque, "cq": cq, "pregunta": pregunta, "esperada": esperada,
                    "respaldo": sorted(_f(G, x) for x in respaldo), "repo": _repo(G, a), "abstencion": abstencion})

    for a in anotados(G):
        est = C.cq3_estado(G, a)
        if est["normalizado"]:
            q(a, 2, "CQ3", f"What is the current status of {_desc(G, a)}?", est["normalizado"], [a])
        nuevos = reemplazos.get(a, [])
        if nuevos:
            q(a, 3, "CQ5", f"Which ADR superseded {_desc(G, a)}?", sorted(_f(G, n) for n in nuevos), [a, *nuevos])
        elif est["normalizado"] not in (None, "superseded"):
            q(a, 3, "CQ5", f"Which ADR superseded {_desc(G, a)}?", "none", [a], abstencion=True)

    t = instantes()
    for p in sup:
        viejo, nuevo = p["reemplazado"], p["nuevo"]
        fv, fn = G.nodes[viejo].get(C.FECHA), G.nodes[nuevo].get(C.FECHA)
        te = t.get((_repo(G, viejo), _f(G, viejo), _f(G, nuevo)))
        if not fv or not fn or not te or fv >= min(fn, te):
            continue
        antes, despues = min(fn, te), max(fn, te)
        medio = _dias(fv, (date.fromisoformat(antes) - date.fromisoformat(fv)).days // 2)
        for fecha, abst in ((medio, False), (_dias(despues, 30), False), (_dias(fv, -30), True)):
            esp = C.cq7_estado_en_fecha(G, viejo, fecha)
            q(viejo, 2, "CQ7", f"What was the status of the decision in {_desc(G, viejo)} on {fecha}?",
              "not_existing" if esp == "no existia" else esp, [viejo, nuevo], abstencion=abst)

    for t in C.temas(G):
        v = C.cq8_vigente(G, t)
        if not v["cadena"] or len(v["cadena"]) < 2 or v["conflicto"]:
            continue
        miembros = C._in(G, t, "hasTopic")
        if not any(r in reemplazos for r in miembros):
            continue                                  # sin reemplazo en el tema no hay historia que recorrer
        vig = v["vigentes"][0]["adr"]
        q(vig, 3, "CQ8", f"In the {_repo(G, vig)} repository, which ADR holds the decision currently in force "
          f"about {v['tema']}?", [_f(G, vig)], miembros)

    # bloque 2 · CQ2: conjunto de alternativas consideradas (al final, para no renumerar las anteriores)
    for a in anotados(G):
        alts = [x["alternativa"] for x in C.cq2_alternativas(G, a)]
        q(a, 2, "CQ2", f"Which alternatives (options) were considered in {_desc(G, a)}?",
          sorted(nombre_corto(x) for x in alts) if alts else "none", [a], abstencion=not alts)

    # bloque 3 · CQ5P: deteccion de la relacion de reemplazo entre un par de ADR (yes/no)
    pares = {(p["nuevo"], p["reemplazado"]) for p in sup}
    por_repo = {}
    for a in anotados(G):
        por_repo.setdefault(_repo(G, a), []).append(a)
    relacionados = {frozenset(x) for x in pares}
    sin_relacion = set()   # (nuevo, otro) ya preguntados: si B reemplaza a dos ADR, el segundo par toma otro ADR
    for nuevo, viejo in sorted(pares):
        candidatos = [x for x in sorted(por_repo[_repo(G, viejo)], key=lambda x: _f(G, x))
                      if x not in (nuevo, viejo) and frozenset((nuevo, x)) not in relacionados
                      and (nuevo, x) not in sin_relacion]
        sin_relacion.update((nuevo, x) for x in candidatos[:1])
        casos = [(nuevo, viejo, "yes"), (viejo, nuevo, "no")] + ([(nuevo, candidatos[0], "no")] if candidatos else [])
        for b, a, esp in casos:
            q(a, 3, "CQ5P", f"In the {_repo(G, a)} repository, does the ADR {_f(G, b)} supersede the ADR "
              f"{_f(G, a)}?", esp, [a, b])
    return out


def nombre_corto(nombre):
    """Nombre de alternativa como lo escribiria quien pregunta: sin enlaces Markdown, sin `codigo`,
    sin 'Option N:' y cortado en la primera explicacion (':', ' - ', '(', ',')."""
    s = re.sub(r"\[([^\]]*)\](\([^)]*\)|\[[^\]]*\])", r"\1", nombre).replace("`", "").strip()
    s = re.sub(r"^(option\s*\d+\s*[:\-–]\s*)", "", s, flags=re.I)
    s = re.split(r":|\s[-–]\s|\(|,", s)[0].strip().rstrip(".")
    return " ".join(s.split()[:8])


def generar_porque(G):
    """Preguntas de porque (CQ2 + justificacion/argumentos, CQ9-17), sin repositorio ni ADR:
    'Why was X chosen over Y?' para cada ADR con >= 2 alternativas, una elegida y alguna razon.
    Esperada: la alternativa elegida. Razones (para medir cobertura del contexto): evidencias del
    gold de la justificacion, los pros de la elegida y los contras de la otra. Drivers: los criterios
    de decision del gold, que solo cuentan en la variante amplia de la puntuacion."""
    part = particion()
    out = []
    for a in anotados(G):
        alts, el = C._out(G, a, "considersAlternative"), C._out(G, a, "selectsAlternative")
        otras = [x for x in alts if x not in el]
        if not el or not otras:
            continue
        el, otra = el[0], otras[0]

        def args(alt, tipo):
            return [G.nodes[x]["evidenceText"] for x in C._out(G, alt, "argumentAlternative")
                    if G.nodes[x].get("type") == tipo]
        razones = ([G.nodes[x]["evidenceText"] for x in C._out(G, a, "hasJustificationStatement")]
                   + args(el, "ProArgumentStatement") + args(otra, "ConArgumentStatement"))
        if not razones:
            continue
        ne, no = nombre_corto(G.nodes[el]["alternativeName"]), nombre_corto(G.nodes[otra]["alternativeName"])
        out.append({"id": f"CQJ-{len(out) + 1:03d}", "particion": part[f"{_repo(G, a)}|{_f(G, a)}"],
                    "bloque": 4, "cq": "CQJ", "pregunta": f"Why was \"{ne}\" chosen over \"{no}\"?",
                    "esperada": ne, "respaldo": [_f(G, a)], "repo": _repo(G, a), "abstencion": False,
                    "razones": razones,
                    "drivers": [G.nodes[x]["evidenceText"] for x in C._out(G, a, "hasDecisionDriverStatement")]})
    return out


def main():
    G = C.cargar(GOLD)
    if sys.argv[1:] == ["--porque"]:
        filas = generar_porque(G)
        with open(DATOS / "consultas_porque.jsonl", "w", encoding="utf-8") as fh:
            for f in filas:
                fh.write(json.dumps(f, ensure_ascii=False) + "\n")
        for f in filas:
            print(f"  {f['particion']:<11} {f['id']}  {len(f['razones'])} razones  {f['pregunta']}")
        print(f"{len(filas)} consultas -> {DATOS / 'consultas_porque.jsonl'}")
        return
    filas = generar(G)
    DATOS.mkdir(exist_ok=True)
    with open(DATOS / "consultas_protocolo.jsonl", "w", encoding="utf-8") as fh:
        for f in filas:
            fh.write(json.dumps(f, ensure_ascii=False) + "\n")
    from collections import Counter
    c = Counter((f["particion"], f["cq"], f["abstencion"]) for f in filas)
    for k in sorted(c):
        print(f"  {k[0]:<11} {k[1]:<4} {'abstencion' if k[2] else '':<10} {c[k]}")
    print(f"{len(filas)} consultas -> {DATOS / 'consultas_protocolo.jsonl'}")


if __name__ == "__main__":
    main()
