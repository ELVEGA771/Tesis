"""Condicion "interfaces" (PRUEBA EXPLORATORIA, opcion C del 2026-11-21): consultar el grafo en vez de leerlo.

    python recuperar_interfaces.py --particion desarrollo [--consultas protocolo|porque] [--limite N]
    python recuperar_interfaces.py --traza "pregunta" --particion desarrollo

Enfoque de KBQA por interfaces (StructGPT, Jiang et al., EMNLP 2023: "invoking-linearization-generation"):
  1. invocar      Qwen no ve el grafo: llama a interfaces GENERICAS del esquema (no una por pregunta) para
                  ubicar el ADR o el tema y leer lo que la pregunta necesita. Hasta MAX_RONDAS rondas.
  2. linealizar   cada llamada y su resultado se escriben como texto; un resultado vacio se escribe
                  explicitamente ("nothing recorded in the graph"), asi la ausencia es un dato del grafo.
  3. generar      el texto pasa como contexto al MISMO prompt de respuesta que usan rag y zep
                  (comparar.responder), con el mismo presupuesto B.

Interfaces (salen del esquema v1.1, no de las CQ): find_adr, find_topic, get_adr_info, get_property
(las 13 propiedades del ADR) y get_relations. No hay interfaz de "estado en una fecha" ni de "decision
vigente": eso lo tiene que razonar el modelo con las fechas y relaciones leidas.
Se lee el mismo grafo del pipeline que usa zep (con temas). No modifica ningun fichero congelado.
"""
from __future__ import annotations

import argparse
import json

import recuperar_zep as Z
from comun import B, chat, n_tokens

C = Z.C
MAX_RONDAS = 5

PROP = {"context": "hasContextStatement", "problem": "hasProblemStatement",
        "decision_drivers": "hasDecisionDriverStatement", "considered_alternatives": "considersAlternative",
        "chosen_alternative": "selectsAlternative", "decision": "hasDecisionStatement",
        "justification": "hasJustificationStatement", "arguments": "hasArgumentStatement",
        "consequences": "hasConsequenceStatement", "confirmation": "hasConfirmationStatement",
        "participants": "hasParticipantStatement", "additional_information": "hasAdditionalInformationStatement",
        "status": "hasStatusStatement"}

S = lambda d, enum=None: {"type": "string", "description": d, **({"enum": enum} if enum else {})}  # noqa: E731
ADR = S("ADR identifier as 'repository/file name' (e.g. 'org/repo/0001-foo.md'), as returned by find_adr.")


def _h(nombre, desc, **props):
    req = [k for k in props if k != "repository"]
    return {"type": "function", "function": {"name": nombre, "description": desc,
                                             "parameters": {"type": "object", "properties": props, "required": req}}}


HERRAMIENTAS = [
    _h("find_adr", "Find ADRs by file name, number or title. Returns up to 5 candidates.",
       query=S("Text that names the ADR."), repository=S("Repository, e.g. 'org/repo' (optional).")),
    _h("find_topic", "Find topics (groups of ADRs that address the same subject, ordered by date). "
       "Returns up to 3 topics with their ADRs.",
       query=S("Subject of the decision."), repository=S("Repository, e.g. 'org/repo' (optional).")),
    _h("get_adr_info", "Registration date, period in force, superseding ADR and topic of one ADR.", adr=ADR),
    _h("get_property", "Statements of one ADR for one property. An empty result means the graph records nothing "
       "of that kind for that ADR.", adr=ADR, property=S("Property to read.", list(PROP))),
    _h("get_relations", "Relations declared between this ADR and other ADRs (supersedes, amends, relates to).",
       adr=ADR),
]

SISTEMA = ("You answer questions about Architecture Decision Records (ADR) stored in a knowledge graph. You cannot "
           "see the graph: you read it by calling the functions. First locate the ADR or the topic the question "
           "refers to (find_adr or find_topic). Then read only what the question needs (get_property, "
           "get_relations, get_adr_info). An empty result means that the graph records nothing of that kind. "
           "When you have read enough, stop calling functions and reply DONE.")


# --- interfaces ---------------------------------------------------------------------
def _adrs(G):
    return [n for n in G.nodes if G.nodes[n].get("type") == "ADR" and G.nodes[n].get("fileName")]


def _id(G, a):
    return f"{Z._repo(G, a)}/{Z._f(G, a)}"


def resolver(G, ref):
    """Nodo del ADR a partir de 'repo/fichero' o del fichero solo (si es unico). None si no se encuentra."""
    ref = (ref or "").strip().strip("`'\"")
    por_id = [a for a in _adrs(G) if _id(G, a).lower() == ref.lower()]
    if por_id:
        return por_id[0]
    fich = [a for a in _adrs(G) if ref.lower().endswith(Z._f(G, a).lower())]
    return fich[0] if len(fich) == 1 else None


def _buscar(part, query, repo, tipo, n):
    from rag import INSTRUCCION, _emb
    ix = Z.indice(part)
    G, ents = ix["G"], ix["entidades"]
    q = _emb().encode([INSTRUCCION + query], normalize_embeddings=True)[0]
    orden = Z.rrf(Z._puestos(list(ix["vec_entidades"] @ q)),
                  Z._puestos(ix["bm25_entidades"].puntuar(query), minimo=0))[0]
    out = []
    for i in orden:
        e = ents[i]
        if G.nodes[e["nodo"]]["type"] != tipo:
            continue
        miembros = [e["nodo"]] if tipo == "ADR" else C._in(G, e["nodo"], "hasTopic")
        if repo and not any(Z._repo(G, a).lower() == repo.lower().strip() for a in miembros):
            continue
        out.append(e)
        if len(out) == n:
            break
    return out


def _texto(G, n, a, prop):
    h = Z._hecho(G, n)
    if h:
        return h[1]
    d = G.nodes[n]
    val = next((v for k, v in d.items() if k.endswith(("Name", "Description")) and v), d.get("evidenceText", ""))
    return f"{Z._f(G, a)} {prop}: {' '.join(str(val).split())}"


def ejecutar(part, nombre, args, leidos):
    """Resultado (texto) de una interfaz; anade a `leidos` los ADR cuyo contenido se leyo."""
    G = Z.indice(part)["G"]
    args = args or {}
    if nombre in ("find_adr", "find_topic"):
        tipo, n = ("ADR", 5) if nombre == "find_adr" else ("Topic", 3)
        es = _buscar(part, args.get("query", ""), args.get("repository"), tipo, n)
        if nombre == "find_adr":
            return "\n".join(f"- {_id(G, e['nodo'])}: \"{G.nodes[e['nodo']].get('title', '')}\"" for e in es) or "no ADR found"
        for e in es:
            leidos.extend(C._in(G, e["nodo"], "hasTopic"))
        return "\n".join(f"- {e['resumen']}" for e in es) or "no topic found"
    a = resolver(G, args.get("adr"))
    if a is None:
        return f"unknown ADR '{args.get('adr')}': call find_adr and use one of the identifiers it returns"
    leidos.append(a)
    if nombre == "get_adr_info":
        return Z._entidad(G, a)[1]
    if nombre == "get_relations":
        rels = sorted({n for _, n, d in G.out_edges(a, data=True) if d.get("relation") in ("sourceADR", "targetADR")})
        return "\n".join(f"- {Z._hecho(G, r)[1]}" for r in rels if Z._hecho(G, r)) or \
            f"nothing recorded in the graph: {Z._f(G, a)} declares no relation with another ADR"
    if nombre == "get_property":
        p = args.get("property")
        if p not in PROP:
            return f"unknown property '{p}'; use one of {list(PROP)}"
        ns = C._out(G, a, PROP[p])
        return "\n".join(f"- {_texto(G, n, a, p)}" for n in ns) or \
            f"nothing recorded in the graph: {Z._f(G, a)} states no {p.replace('_', ' ')}"
    return f"unknown function {nombre}"


# --- invocar, linealizar ------------------------------------------------------------------
def contexto(pregunta, part, traza=False):
    msgs = [{"role": "system", "content": SISTEMA}, {"role": "user", "content": f"Question: {pregunta}"}]
    lineas, leidos, llamadas = [], [], 0
    for ronda in range(MAX_RONDAS):
        msg = chat(msgs, herramientas=HERRAMIENTAS, registro="interfaces", etiqueta=f"invocar|{ronda + 1}")
        calls = msg.get("tool_calls") or []
        if not calls:
            break
        msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        for c in calls:
            f, args = c["function"]["name"], c["function"].get("arguments") or {}
            res = ejecutar(part, f, args, leidos)
            llamadas += 1
            msgs.append({"role": "tool", "tool_name": f, "content": res})
            lineas.append(f"{f}({', '.join(f'{k}={v}' for k, v in args.items())}) ->\n{res}")
    cab = "Information read from the knowledge graph (function call -> result):"
    ctx, total = [cab], n_tokens(cab)
    for l in lineas:                                  # mismo presupuesto B que las demas condiciones
        t = n_tokens(l) + 1
        if total + t > B:
            break
        ctx.append(l)
        total += t
    ctx = "\n\n".join(ctx) if lineas else cab + "\n(no function was called)"
    usados = list(dict.fromkeys(leidos))
    if traza:
        return ctx, usados, llamadas, msgs
    return ctx, usados, llamadas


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
    comparar.CONTEXTO["interfaces"] = contexto       # se registra aqui para no tocar comparar.py (congelado)
    if not a.resumen:
        comparar.correr(a.particion, "interfaces", a.limite, a.consultas)
    comparar.resumen(a.particion, a.consultas)


if __name__ == "__main__":
    main()
