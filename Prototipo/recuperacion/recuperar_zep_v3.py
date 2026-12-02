"""Condicion "zep_v3": zep_v2 (congelado el 2026-11-21) + S3, el subgrafo de los ADR que nombra la pregunta.

    python recuperar_zep_v3.py --particion desarrollo [--consultas protocolo|porque] [--limite N]
    python recuperar_zep_v3.py --traza "pregunta" --particion desarrollo     # contexto sin llamar al modelo

Motivo (fallo 2, 2026-11-20/22). zep_v2 ya escribe la ausencia en la ficha del ADR ("not stated in the ADR:
considered alternatives, ...") y ordena por distancia al ADR nombrado, pero despues RELLENA el presupuesto con
los hechos mas parecidos, que son los de los ADR vecinos del mismo tema. Medido sin modelo en las CQ2 de
prueba: en las de abstencion, 38 % de los hechos son del ADR nombrado y 38 % de otros ADR del mismo tema (en
CQ2-139, 6 propios y 14 de Redbird, Kong y Nginx). Qwen 4B toma esas alternativas ajenas como respuesta; con el
MISMO contexto gemma4:26b se abstiene (CQ2-153, desarrollo, grafo del codebook): la estructura tiene el dato y
el distractor lo pone la recuperacion.

  S3  subgrafo por pregunta (question-specific subgraph; Sun et al., GRAFT-Net 2018 y PullNet 2019; Zep 3.2
      ya designa un nodo central). Si la pregunta nombra uno o varios ADR (por su fichero), el contexto se
      limita a:
        - los hechos de esos ADR (sus enunciados, alternativas, estado y relaciones que declaran);
        - los hechos de relacion que los tocan aunque los declare otro ADR (CQ5: a veces solo el nuevo
          declara "supersedes");
        - las fichas de esos ADR (con sus ausencias), las de sus vecinos por una relacion declarada (nombre,
          fechas, vigencia; NO sus enunciados) y la de su tema (cadena con fechas, para CQ7 y CQ8).
      No se rellena con otros hechos. Varios ADR nombrados (p. ej. "por que B reemplazo a A") son todos
      centro. Si la pregunta no nombra ningun ADR (CQ8, porque, buena parte del juicio), todo es la v2.

El orden (distancia al centro de la v2, luego RRF), K, B, la plantilla y la agrupacion por ADR son los de la v2.
recuperar_zep.py, recuperar_zep_v2.py y comparar.py no se modifican.
"""
from __future__ import annotations

import argparse

import recuperar_zep as Z
import recuperar_zep_v2 as V2
from comun import B, n_tokens

C = Z.C


def nombrados(G, pregunta):
    """Todos los ADR cuyo fichero nombra la pregunta (si un fichero se repite entre repositorios, los del
    repositorio que tambien nombra). El primero es el centro de la v2 (adr_nombrado)."""
    p = pregunta.lower()
    cand = [a for a in G.nodes if G.nodes[a].get("type") == "ADR" and G.nodes[a].get("fileName")
            and G.nodes[a]["fileName"].lower() in p]
    mismo_repo = [a for a in cand if Z._repo(G, a).lower() in p]
    cand = mismo_repo or cand
    centro = V2.adr_nombrado(G, pregunta)
    return [centro] + sorted(a for a in cand if a != centro) if centro else []


def _extremos(G, n):
    return set(C._in(G, n, "sourceADR")) | set(C._in(G, n, "targetADR"))


def subgrafo(G, centros):
    """(ADR cuyos hechos entran, nodos de relacion que tocan a los centros, ADR y temas cuya ficha entra)."""
    rels = {n for n, d in G.nodes(data=True) if d.get("type") == "RelationshipStatement" and _extremos(G, n) & centros}
    vecinos = set().union(*(_extremos(G, n) for n in rels)) - centros if rels else set()
    temas = {t for a in centros for t in C._out(G, a, "hasTopic")}
    return rels, centros | vecinos | temas


def contexto(pregunta, part, traza=False):
    ix = V2.indice(part)
    G, hechos, entidades = ix["G"], ix["hechos"], ix["entidades"]
    r = V2.buscar(pregunta, part)
    orden_h, _ = Z.rrf(*r["hechos"])
    orden_e, _ = Z.rrf(*r["entidades"])
    centro = V2.adr_nombrado(G, pregunta)
    if centro is not None:                                # S2 de la v2, sin cambios
        dc = Z.distancias(G, [centro], saltos=len(G))
        lejos = len(G) + 1
        puesto_h = {i: p for p, i in enumerate(orden_h)}
        puesto_e = {i: p for p, i in enumerate(orden_e)}
        orden_h = sorted(orden_h, key=lambda i: (V2._dist_hecho(hechos[i], dc, lejos), puesto_h[i]))
        orden_e = sorted(orden_e, key=lambda i: (dc.get(entidades[i]["nodo"], lejos), puesto_e[i]))
        # S3: solo el subgrafo de los ADR nombrados
        centros = set(nombrados(G, pregunta))
        rels, fichas = subgrafo(G, centros)
        orden_h = [i for i in orden_h if hechos[i]["adr"] in centros or hechos[i]["nodo"] in rels]
        orden_e = [i for i in orden_e if entidades[i]["nodo"] in fichas]
    # constructor: el de la v2, sin cambios
    cab_h = ("These are the most relevant facts and their valid date ranges (the period in which the ADR that "
             "states the fact was in force).\nformat: FACT (Date range: from - to)\n<FACTS>")
    cab_e = "</FACTS>\nThese are the most relevant entities.\nformat: ENTITY_NAME: entity summary\n<ENTITIES>"
    fin = "</ENTITIES>"
    total = n_tokens("\n".join((cab_h, cab_e, fin))) + 3
    i_centro = next((i for i, e in enumerate(entidades) if e["nodo"] == centro), None) if centro else None
    reserva = n_tokens(entidades[i_centro]["resumen"]) + 1 if i_centro is not None else 0
    total += reserva
    lin_h, lin_e, usados = [], [], []
    cab_adr = lambda a: f"Facts stated in {Z._repo(G, a)}/{Z._f(G, a)}:"  # noqa: E731
    for i in orden_h[:Z.K]:
        h = hechos[i]
        rango = Z._rango_hecho(G, h) if h["nodo"] is not None else Z._rango(G, h["adr"])
        linea = f"{h['texto']} (Date range: {rango})"
        a = h["adr"]
        t = n_tokens(linea) + 1 + (0 if a in usados else n_tokens(cab_adr(a)) + 1)
        if total + t > B:
            continue
        lin_h.append((i, linea))
        total += t
        usados.append(a)
    grupos = {}
    for i, linea in lin_h:
        grupos.setdefault(hechos[i]["adr"], []).append(linea)
    bloque_h = [x for a, ls in grupos.items() for x in (cab_adr(a), *ls)]
    total -= reserva
    for i in orden_e[:Z.K]:
        t = n_tokens(entidades[i]["resumen"]) + 1
        if total + t > B:
            continue
        lin_e.append((i, entidades[i]["resumen"]))
        total += t
        n = entidades[i]["nodo"]
        usados.extend([n] if G.nodes[n]["type"] == "ADR" else C._in(G, n, "hasTopic"))
    ctx = "\n".join([cab_h, *bloque_h, cab_e, *(x for _, x in lin_e), fin])
    usados = list(dict.fromkeys(usados))
    if traza:
        return ctx, usados, len(hechos) + len(entidades), {**r, "centro": centro, "orden_h": orden_h,
                                                              "lin_h": lin_h, "lin_e": lin_e}
    return ctx, usados, len(hechos) + len(entidades)


def main():
    import comparar
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="desarrollo")
    ap.add_argument("--consultas", choices=list(comparar.CONSULTAS), default="protocolo")
    ap.add_argument("--limite", type=int)
    ap.add_argument("--traza", metavar="PREGUNTA")
    ap.add_argument("--resumen", action="store_true")
    a = ap.parse_args()
    if a.traza:
        print(contexto(a.traza, a.particion)[0])
        return
    comparar.CONTEXTO["zep_v3"] = contexto      # se registra aqui para no tocar comparar.py (congelado)
    if not a.resumen:
        comparar.correr(a.particion, "zep_v3", a.limite, a.consultas)
    comparar.resumen(a.particion, a.consultas)


if __name__ == "__main__":
    main()
