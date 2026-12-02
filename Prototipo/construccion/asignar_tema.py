"""Asignacion del tema (CQ4/CQ8): paso posterior al pipeline, que no extrae el tema (pipeline.py:44).

    python asignar_tema.py --particion desarrollo     -> datos/temas/desarrollo.json

Qwen lee un ADR y le asigna un tema. Los ADR de una misma cadena de reemplazo comparten el tema
(esquema v1.1: "se asigna, no se extrae"): se genera una sola vez, con el ADR mas antiguo de la
cadena, y los demas lo heredan. Los grafos del pipeline (datos/grafos) no se tocan: el tema se guarda
aparte y recuperar_zep.py lo anade como nodos Topic al cargar. Las llamadas quedan en
registros/temas.jsonl (costo de construccion).
"""
from __future__ import annotations

import argparse
import json
import re
import sys

import networkx as nx

from comun import DATOS, TESIS, chat, texto_adr

sys.path.insert(0, str(TESIS / "Ontologia" / "outputs" / "esquema_v1_1"))
import consultas as C  # noqa: E402

MAX_CARACTERES = 6000
SISTEMA = ("You label Architecture Decision Records (ADR) with their topic. The topic is the subject the "
           "decision is about (the problem area), not the option that was chosen. Reply with a JSON object "
           "{\"topic\": \"...\"}: a lowercase noun phrase of 2 to 5 words.")


def grafo(part):
    gs = [nx.node_link_graph(json.load(open(f, encoding="utf-8"))["grafo"], directed=True, multigraph=True,
                             edges="links") for f in sorted((DATOS / "grafos" / part).glob("*.json"))]
    return nx.compose_all(gs)


def cadenas(G):
    """Componentes conexas de las relaciones de reemplazo; un ADR suelto es una cadena de uno.
    Cada cadena va ordenada del ADR mas antiguo al mas reciente (fecha de registro, luego fichero)."""
    H = nx.Graph()
    H.add_nodes_from(C.adrs(G))
    H.add_edges_from((n, a) for (n, a) in C._declaraciones(G, "reltype_supersedes") if n in H and a in H)
    orden = lambda a: (G.nodes[a].get(C.FECHA) or "9999", G.nodes[a]["fileName"])  # noqa: E731
    return sorted((sorted(c, key=orden) for c in nx.connected_components(H)), key=lambda c: orden(c[0]))


def tema_de(repo, fichero):
    msg = chat([{"role": "system", "content": SISTEMA},
                {"role": "user", "content": f"ADR file: {fichero}\n\n{texto_adr(repo, fichero)[:MAX_CARACTERES]}"}],
               etiqueta=f"{repo}|{fichero}", registro="temas", format="json")
    try:
        t = json.loads(re.search(r"\{.*\}", msg["content"], re.S).group(0))["topic"]
    except (AttributeError, KeyError, json.JSONDecodeError):
        t = ""
    return " ".join(str(t).lower().split())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", required=True)
    part = ap.parse_args().particion
    G = grafo(part)
    out = []
    for c in cadenas(G):
        primero = c[0]
        repo = G.nodes[C._out(G, primero, "belongsToRepository")[0]]["repositoryName"]
        tema = tema_de(repo, G.nodes[primero]["fileName"])
        out.append({"repo": repo, "tema": tema, "generado_de": G.nodes[primero]["fileName"],
                    "miembros": [G.nodes[a]["fileName"] for a in c]})
        print(f"  {tema or '(sin tema)':<45} {repo}  {' -> '.join(out[-1]['miembros'])}")
    (DATOS / "temas").mkdir(exist_ok=True)
    f = DATOS / "temas" / f"{part}.json"
    json.dump(out, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(out)} temas ({sum(len(x['miembros']) > 1 for x in out)} de cadena) -> {f}")


if __name__ == "__main__":
    main()
