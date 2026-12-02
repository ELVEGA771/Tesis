"""Condicion "zep_v2": la recuperacion de recuperar_zep.py (v1, congelada el 2026-11-15) con dos cambios.

    python recuperar_zep_v2.py --particion desarrollo [--limite N] [--consultas protocolo]
    python recuperar_zep_v2.py --traza "pregunta" --particion prueba     # contexto sin llamar a Qwen

Motivo (fallo de estructura que pidio corregir el tutor el 2026-11-20): cuando la respuesta es "none"
(p. ej. CQ2-139, un ADR sin alternativas), la v1 llena los K = 20 hechos con los de los ADR vecinos de la
cadena y el contexto no dice en ningun sitio que el ADR no tiene alternativas. En prueba, en las CQ2 de
abstencion solo el 38 % de los hechos eran del ADR nombrado (66 % en las CQ2 con respuesta).

  S1  hechos de ausencia (enunciados negativos; Arnaout et al., 2021): para CADA propiedad del esquema que
      un ADR no tiene, un hecho "<ADR> considered alternatives: none stated in the ADR". Se aplica a todas
      las propiedades por igual (no solo a las alternativas). Supuesto de mundo cerrado por documento: el
      ADR es la fuente completa de lo que el pipeline extrae de el (Hogan et al.: el mundo cerrado puede
      suponerse para algunas propiedades). Van en la FICHA del ADR (su resumen de entidad), en una sola
      linea "not stated in the ADR: considered alternatives, justification, ...". Primera corrida (v2a,
      desarrollo 33/43): un hecho por propiedad; ~10 hechos "none" por ADR ocupaban los K lugares a
      distancia 1 y dejaban fuera hechos de los ADR de la cadena (CQ8-122).
  S2  reordenador por distancia al nodo central (Zep, seccion 3.2: "node distance reranker that reorders
      results based on their graph distance from a designated centroid node"). El centro DESIGNADO es el
      ADR que nombra la pregunta (su fichero aparece en el texto); los resultados se ordenan por distancia a
      el y, a igual distancia, por la fusion RRF de la v1. Si la pregunta no nombra un ADR, no hay centro.
      Su ficha se reserva antes que los hechos para que siempre entre en el presupuesto B.

Corridas en desarrollo (declararlas): v2a (ausencias como hechos, centro = primera semilla) 33/43; v2b
(ausencias en la ficha) 35/43 pero porque 5/6 con razones en contexto 0.67 -> 0.33, porque las preguntas
de porque no nombran el ADR y la primera semilla era otro ADR; v2c (centro designado) es esta.

Lo demas (busqueda coseno + BM25 + BFS, K, presupuesto B, plantilla y agrupacion por ADR) es la v1 sin
cambios; recuperar_zep.py y comparar.py no se modifican (sus sha256 siguen los de zep_congelado.json).
"""
from __future__ import annotations

import argparse
from functools import lru_cache

import recuperar_zep as Z
from comun import B, n_tokens

C = Z.C

# propiedad del ADR -> como se nombra en el hecho de ausencia (todas las del esquema que salen de un ADR)
PROPIEDADES = [("hasContextStatement", "context"), ("hasProblemStatement", "problem statement"),
               ("hasDecisionDriverStatement", "decision drivers"), ("considersAlternative", "considered alternatives"),
               ("selectsAlternative", "chosen alternative among the considered ones"),
               ("hasDecisionStatement", "decision"), ("hasJustificationStatement", "justification"),
               ("hasArgumentStatement", "arguments for or against the options"),
               ("hasConsequenceStatement", "consequences"), ("hasConfirmationStatement", "confirmation"),
               ("hasParticipantStatement", "participants"),
               ("hasAdditionalInformationStatement", "additional information"),
               ("hasStatusStatement", "declared status")]
# (tipo, el ADR es el nuevo / el afectado) -> nombre
RELACIONES = [("reltype_supersedes", True, "supersedes another ADR"), ("reltype_supersedes", False, "superseded by"),
              ("reltype_amends", True, "amends another ADR"), ("reltype_amends", False, "amended by"),
              ("reltype_relatesTo", None, "related ADRs")]


def ausencias(G):
    """[(adr, texto)] un hecho por propiedad o relacion que el ADR no tiene."""
    decl = {t: Z.C._declaraciones(G, t) for t, _, _ in RELACIONES}
    out = []
    for a in sorted(n for n in G.nodes if G.nodes[n].get("type") == "ADR" and G.nodes[n].get("fileName")):
        f = Z._f(G, a)
        for prop, nombre in PROPIEDADES:
            if not C._out(G, a, prop):
                out.append((a, f"{f} {nombre}: none stated in the ADR"))
        for tipo, nuevo, nombre in RELACIONES:
            pares = decl[tipo]
            tiene = any((n == a) if nuevo else (v == a) for n, v in pares) if nuevo is not None else \
                any(a in par for par in pares)
            if not tiene:
                out.append((a, f"{f} {nombre}: none stated in the ADR"))
    return out


FICHA = True   # True: la ausencia va en la ficha del ADR (una linea); False: un hecho por propiedad (corrida v2a)


@lru_cache
def indice(part):
    v1 = Z.indice(part)
    G = v1["G"]
    if FICHA:
        faltan = {}
        for a, t in ausencias(G):
            faltan.setdefault(a, []).append(t.split(" ", 1)[1].removesuffix(": none stated in the ADR"))
        entidades = [{**e, "resumen": e["resumen"] + (f"; not stated in the ADR: {', '.join(faltan[e['nodo']])}"
                                                      if e["nodo"] in faltan else "")} for e in v1["entidades"]]
        return {**v1, "entidades": entidades, "n_ausencias": sum(map(len, faltan.values()))}
    from rag import _emb
    import numpy as np
    nuevos = [{"nodo": None, "adr": a, "texto": t, "tipo": "Ausencia"} for a, t in ausencias(G)]
    hechos = v1["hechos"] + nuevos
    vec = _emb().encode([h["texto"] for h in nuevos], normalize_embeddings=True)
    return {**v1, "hechos": hechos, "vec_hechos": np.vstack([v1["vec_hechos"], vec]),
            "bm25_hechos": Z.BM25([h["texto"] for h in hechos]), "n_ausencias": len(nuevos)}


def _dist_hecho(h, dist, lejos):
    """Distancia de un hecho al centro; el hecho de ausencia cuelga del ADR, como sus afirmaciones."""
    if h["nodo"] is not None:
        return dist.get(h["nodo"], lejos)
    return dist[h["adr"]] + 1 if h["adr"] in dist else lejos


def adr_nombrado(G, pregunta):
    """Nodo central designado (Zep 3.2): el ADR cuyo fichero nombra la pregunta; con varios candidatos, el del
    repositorio que tambien nombra y, si sigue habiendo empate, el fichero mas largo. None si no nombra ninguno."""
    p = pregunta.lower()
    cand = [a for a in G.nodes if G.nodes[a].get("type") == "ADR" and G.nodes[a].get("fileName")
            and G.nodes[a]["fileName"].lower() in p]
    if not cand:
        return None
    mismo_repo = [a for a in cand if Z._repo(G, a).lower() in p]
    return max(mismo_repo or cand, key=lambda a: (len(G.nodes[a]["fileName"]), a))


def buscar(pregunta, part):
    """Igual que Z.buscar, pero sobre el indice con los hechos de ausencia."""
    from rag import INSTRUCCION, _emb
    ix = indice(part)
    G, hechos, entidades = ix["G"], ix["hechos"], ix["entidades"]
    q = _emb().encode([INSTRUCCION + pregunta], normalize_embeddings=True)[0]
    e_cos = Z._puestos(list(ix["vec_entidades"] @ q))
    e_bm = Z._puestos(ix["bm25_entidades"].puntuar(pregunta), minimo=0)
    semillas = [entidades[i]["nodo"] for i in Z.rrf(e_cos, e_bm)[0][:Z.SEMILLAS]]
    dist = Z.distancias(G, semillas)
    lejos = Z.SALTOS + 1
    e_bfs = Z._puestos([-dist.get(e["nodo"], lejos) - e_cos[i] / 1e6 for i, e in enumerate(entidades)], minimo=-lejos)
    h_cos = Z._puestos(list(ix["vec_hechos"] @ q))
    h_bm = Z._puestos(ix["bm25_hechos"].puntuar(pregunta), minimo=0)
    h_bfs = Z._puestos([-_dist_hecho(h, dist, lejos) - h_cos[i] / 1e6 for i, h in enumerate(hechos)], minimo=-lejos)
    return {"semillas": semillas, "dist": dist, "hechos": (h_cos, h_bm, h_bfs), "entidades": (e_cos, e_bm, e_bfs)}


def contexto(pregunta, part, traza=False):
    ix = indice(part)
    G, hechos, entidades = ix["G"], ix["hechos"], ix["entidades"]
    r = buscar(pregunta, part)
    orden_h, pts_h = Z.rrf(*r["hechos"])
    orden_e, pts_e = Z.rrf(*r["entidades"])
    # S2: si la pregunta designa un ADR, reordenar por distancia a el; a igual distancia, el orden RRF.
    # Sin ADR nombrado (porque, temas de CQ8) no hay centro y queda el orden RRF de la v1.
    centro = adr_nombrado(G, pregunta)
    if centro is not None:
        dc = Z.distancias(G, [centro], saltos=len(G))
        lejos = len(G) + 1
        puesto_h = {i: p for p, i in enumerate(orden_h)}
        puesto_e = {i: p for p, i in enumerate(orden_e)}
        orden_h = sorted(orden_h, key=lambda i: (_dist_hecho(hechos[i], dc, lejos), puesto_h[i]))
        orden_e = sorted(orden_e, key=lambda i: (dc.get(entidades[i]["nodo"], lejos), puesto_e[i]))
    # constructor: el de la v1, sin cambios
    cab_h = ("These are the most relevant facts and their valid date ranges (the period in which the ADR that "
             "states the fact was in force).\nformat: FACT (Date range: from - to)\n<FACTS>")
    cab_e = "</FACTS>\nThese are the most relevant entities.\nformat: ENTITY_NAME: entity summary\n<ENTITIES>"
    fin = "</ENTITIES>"
    total = n_tokens("\n".join((cab_h, cab_e, fin))) + 3
    # la ficha del centro (con sus ausencias) se reserva antes de los hechos: si no, los hechos llenan B y la
    # ficha no entra (46 preguntas de prueba). orden_e empieza por el centro (distancia 0), asi que entra primero.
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
    total -= reserva                                   # se libera: el bucle la vuelve a contar al escribirla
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
    comparar.CONTEXTO["zep_v2"] = contexto      # se registra aqui para no tocar comparar.py (congelado)
    if not a.resumen:
        comparar.correr(a.particion, "zep_v2", a.limite, a.consultas)
    comparar.resumen(a.particion, a.consultas)


if __name__ == "__main__":
    main()
