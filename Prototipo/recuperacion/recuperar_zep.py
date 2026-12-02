"""Recuperacion sobre el grafo al estilo de Zep (Rasmussen et al., 2025, seccion 3): condicion "zep".

    f(pregunta) = constructor(reordenar(buscar(pregunta)))

  buscar      tres busquedas (Zep 3.1): similitud coseno, texto completo BM25 y recorrido en anchura
              (BFS) desde las entidades mejor situadas. Se busca sobre HECHOS (una afirmacion del ADR o
              una declaracion de relacion; en Zep, el campo fact de una arista) y sobre ENTIDADES (ADR y
              temas; en Zep, el nombre de la entidad y el de la comunidad).
  reordenar   Reciprocal Rank Fusion de las tres listas (Zep 3.2; Cormack et al., 2009, k = 60).
  constructor texto con la plantilla de Zep: cada hecho con su rango de validez y, despues, las entidades.

Adaptaciones (declararlas): el hecho es un nodo-afirmacion, no una arista; el rango de validez se
calcula al escribir (registro del ADR -> registro del ADR que lo reemplaza) en vez de guardarse en la
arista; el tema hace de comunidad (asignar_tema.py); el modelo de embeddings es el mismo bge-base que
usa el RAG, no BGE-m3; no hay episodios ni reordenador con modelo; los hechos elegidos se escriben
agrupados por el ADR que los afirma (Zep los lista seguidos). El contexto respeta el mismo
presupuesto B que las demas condiciones.
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from functools import lru_cache

import networkx as nx

from comun import B, DATOS, TESIS, n_tokens

sys.path.insert(0, str(TESIS / "Ontologia" / "outputs" / "esquema_v1_1"))
import consultas as C  # noqa: E402

K = 20          # hechos y entidades que se recuperan (Zep, seccion 4: "the 20 most relevant edges and entity nodes")
RRF_K = 60      # constante de Reciprocal Rank Fusion (Cormack et al., 2009)
SEMILLAS = 3    # entidades desde las que parte el recorrido en anchura
SALTOS = 3      # ADR -> tema -> ADR de la cadena -> sus hechos

ESQUEMA = {"Class", "ObjectProperty", "DatatypeProperty", "Restriction", "Datatype"}
CONCENTRADORES = {"Repository", "NormalizedStatus", "RelationType"}   # se leen, no se atraviesan
ETIQUETA = {"DecisionStatement": ("decision", "decisionSummary"),
            "ContextStatement": ("context", "contextDescription"),
            "ProblemStatement": ("problem", "problemDescription"),
            "DecisionDriverStatement": ("decision driver", "driverDescription"),
            "JustificationStatement": ("justification", "justificationDescription"),
            "ProArgumentStatement": ("argument in favor", "argumentDescription"),
            "ConArgumentStatement": ("argument against", "argumentDescription"),
            "NeutralArgumentStatement": ("argument", "argumentDescription"),
            "PositiveConsequenceStatement": ("positive consequence", "consequenceDescription"),
            "NegativeConsequenceStatement": ("negative consequence", "consequenceDescription"),
            "NeutralConsequenceStatement": ("consequence", "consequenceDescription")}


# --- grafo con temas ---------------------------------------------------------------
@lru_cache
def grafo(part):
    gs = [nx.node_link_graph(json.load(open(f, encoding="utf-8"))["grafo"], directed=True, multigraph=True,
                             edges="links") for f in sorted((DATOS / "grafos" / part).glob("*.json"))]
    G = nx.compose_all(gs)
    f = DATOS / "temas" / f"{part}.json"
    if f.exists():
        por_fichero = {(_repo(G, a), G.nodes[a]["fileName"]): a for a in C.adrs(G)}
        for t in json.load(open(f, encoding="utf-8")):
            if not t["tema"]:
                continue
            nodo = f"topic_{t['repo'].replace('/', '_')}__{t['generado_de'].removesuffix('.md')}"
            G.add_node(nodo, type="Topic", topicName=t["tema"])
            for m in t["miembros"]:
                G.add_edge(por_fichero[(t["repo"], m)], nodo, relation="hasTopic")
    return G


def _repo(G, a):
    r = C._out(G, a, "belongsToRepository")
    return G.nodes[r[0]]["repositoryName"] if r else "?"


def _f(G, a):
    return G.nodes[a]["fileName"]


def validez(G, a):
    """(desde, hasta, quien): registro del ADR -> registro del primer ADR que lo reemplaza (None = vigente)."""
    desde, hasta, quien = G.nodes[a].get(C.FECHA), None, None
    for (nuevo, viejo) in C._declaraciones(G, "reltype_supersedes"):
        f = G.nodes[nuevo].get(C.FECHA)
        if viejo == a and f and (hasta is None or f < hasta):
            hasta, quien = f, nuevo
    return desde, hasta, quien


def _rango(G, a):
    desde, hasta, _ = validez(G, a)
    return f"{desde or 'unknown'} - {hasta or 'present'}"


def _rango_hecho(G, h):
    """Rango en el que el hecho es cierto. Lo que afirma un ADR vale mientras el ADR esta vigente; el
    estado 'superseded' es la excepcion: empieza a ser cierto cuando llega el ADR que lo reemplaza
    (en Zep, el hecho nuevo fija el t_invalid del anterior)."""
    _, hasta, _ = validez(G, h["adr"])
    if h["tipo"] == "StatusStatement" and hasta and "status_superseded" in C._out(G, h["nodo"], "hasNormalizedStatus"):
        return f"{hasta} - present"
    return _rango(G, h["adr"])


# --- hechos y entidades --------------------------------------------------------------
def _hecho(G, n):
    """(ADR al que pertenece, texto) de un nodo-afirmacion; None si el nodo no es un hecho."""
    d, t = G.nodes[n], G.nodes[n].get("type")
    limpio = lambda s: " ".join(str(s).split())  # noqa: E731
    if t == "RelationshipStatement":
        s, o, por = C._in(G, n, "sourceADR"), C._in(G, n, "targetADR"), C._in(G, n, "declaringADR")
        tipo = (C._out(G, n, "relationType") or ["reltype_?"])[0].removeprefix("reltype_")
        if s and o and por:
            return por[0], f"{_f(G, s[0])} {tipo} {_f(G, o[0])} (declared in {_f(G, por[0])})"
    elif t == "StatusStatement":
        a = C._in(G, n, "hasStatusStatement")
        norm = (C._out(G, n, "hasNormalizedStatus") or ["status_unknown"])[0].removeprefix("status_")
        if a:
            return a[0], f"{_f(G, a[0])} status: \"{limpio(d.get('declaredStatusLiteral', ''))}\" (normalized: {norm})"
    elif t == "Alternative":
        a = C._in(G, n, "considersAlternative")
        if a:
            elegida = " [chosen]" if n in C._out(G, a[0], "selectsAlternative") else ""
            return a[0], f"{_f(G, a[0])} considered alternative: \"{limpio(d.get('alternativeName', ''))}\"{elegida}"
    elif t in ETIQUETA:
        etiqueta, campo = ETIQUETA[t]
        a = [u for u in G.predecessors(n) if G.nodes[u].get("type") == "ADR"]
        alt = [G.nodes[u].get("alternativeName") for u in C._in(G, n, "argumentAlternative")]
        sobre = f" about \"{limpio(alt[0])}\"" if alt and alt[0] else ""
        if a and d.get(campo):
            return a[0], f"{_f(G, a[0])} {etiqueta}{sobre}: {limpio(d[campo])}"
    return None


def _entidad(G, n):
    """(nombre para buscar, resumen para el contexto) de un ADR o de un tema."""
    d = G.nodes[n]
    if d.get("type") == "ADR":
        desde, hasta, quien = validez(G, n)
        nombre = f"{_repo(G, n)}/{_f(G, n)} \"{d.get('title', '')}\""
        tema = [G.nodes[t]["topicName"] for t in C._out(G, n, "hasTopic")]
        resumen = (f"{nombre}: registered {desde or 'unknown'}; in force {desde or 'unknown'} - "
                   f"{hasta + ' (superseded by ' + _f(G, quien) + ')' if hasta else 'present'}"
                   + (f"; topic: {tema[0]}" if tema else ""))
        return nombre, resumen
    miembros = sorted(C._in(G, n, "hasTopic"), key=lambda a: (G.nodes[a].get(C.FECHA) or "9999", _f(G, a)))
    repo = _repo(G, miembros[0]) if miembros else "?"
    nombre = f"topic \"{d['topicName']}\" in {repo}"
    linea = " -> ".join(f"{_f(G, a)} ({G.nodes[a].get(C.FECHA) or 'unknown'})"
                        + (" [in force]" if validez(G, a)[1] is None else "") for a in miembros)
    return nombre, f"{nombre}: {linea}"


def _pal(s):
    return re.findall(r"[a-z0-9]+", s.lower())


class BM25:
    """Okapi BM25 (k1 = 1.2, b = 0.75, los valores por defecto de Lucene, que es lo que usa Zep)."""

    def __init__(self, textos, k1=1.2, b=0.75):
        self.docs = [Counter(_pal(t)) for t in textos]
        self.largo = [sum(d.values()) for d in self.docs]
        self.media = sum(self.largo) / max(1, len(self.docs))
        df = Counter(w for d in self.docs for w in d)
        n = len(self.docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}
        self.k1, self.b = k1, b

    def puntuar(self, consulta):
        q = set(_pal(consulta))
        out = []
        for d, largo in zip(self.docs, self.largo):
            norma = self.k1 * (1 - self.b + self.b * largo / self.media)
            out.append(sum(self.idf[w] * d[w] * (self.k1 + 1) / (d[w] + norma) for w in q if w in d))
        return out


@lru_cache
def indice(part):
    from rag import _emb
    G = grafo(part)
    hechos = []
    for n in sorted(G.nodes):
        h = _hecho(G, n)
        if h:
            hechos.append({"nodo": n, "adr": h[0], "texto": h[1], "tipo": G.nodes[n].get("type")})
    entidades = []
    for n in sorted(G.nodes):
        if G.nodes[n].get("type") == "Topic" or (G.nodes[n].get("type") == "ADR" and G.nodes[n].get("fileName")):
            nombre, resumen = _entidad(G, n)
            entidades.append({"nodo": n, "nombre": nombre, "resumen": resumen})
    vec = lambda textos: _emb().encode(textos, normalize_embeddings=True)  # noqa: E731
    return {"G": G, "hechos": hechos, "entidades": entidades,
            "vec_hechos": vec([h["texto"] for h in hechos]), "vec_entidades": vec([e["nombre"] for e in entidades]),
            "bm25_hechos": BM25([h["texto"] for h in hechos]), "bm25_entidades": BM25([e["nombre"] for e in entidades])}


# --- buscar, reordenar, construir --------------------------------------------------------
def distancias(G, semillas, saltos=SALTOS):
    """Recorrido en anchura sin direccion desde las semillas. {nodo: saltos}, hasta `saltos`."""
    dist, frontera = {s: 0 for s in semillas}, list(semillas)
    for paso in range(1, saltos + 1):
        sig = []
        for u in frontera:
            if G.nodes[u].get("type") in CONCENTRADORES:
                continue
            for v in sorted(set(G.successors(u)) | set(G.predecessors(u))):
                if v not in dist and G.nodes[v].get("type") not in ESQUEMA:
                    dist[v] = paso
                    sig.append(v)
        frontera = sig
    return dist


def _puestos(puntos, minimo=None):
    """{indice: puesto} (1 = mejor) por puntuacion descendente; con `minimo`, solo los que lo superan."""
    orden = sorted((i for i, p in enumerate(puntos) if minimo is None or p > minimo), key=lambda i: (-puntos[i], i))
    return {i: r for r, i in enumerate(orden, 1)}


def rrf(*listas):
    """Reciprocal Rank Fusion: suma de 1 / (RRF_K + puesto) en cada lista donde aparece el candidato."""
    total = Counter()
    for puestos in listas:
        for i, r in puestos.items():
            total[i] += 1 / (RRF_K + r)
    return sorted(total, key=lambda i: (-total[i], i)), total


def buscar(pregunta, part):
    from rag import INSTRUCCION, _emb
    ix = indice(part)
    G, hechos, entidades = ix["G"], ix["hechos"], ix["entidades"]
    q = _emb().encode([INSTRUCCION + pregunta], normalize_embeddings=True)[0]
    # entidades: coseno y BM25 sobre el nombre -> semillas del recorrido
    e_cos = _puestos(list(ix["vec_entidades"] @ q))
    e_bm = _puestos(ix["bm25_entidades"].puntuar(pregunta), minimo=0)
    semillas = [entidades[i]["nodo"] for i in rrf(e_cos, e_bm)[0][:SEMILLAS]]
    dist = distancias(G, semillas)
    lejos = SALTOS + 1
    e_bfs = _puestos([-dist.get(e["nodo"], lejos) - e_cos[i] / 1e6 for i, e in enumerate(entidades)], minimo=-lejos)
    # hechos: coseno, BM25 y recorrido (mas cerca primero; empates, por coseno)
    h_cos = _puestos(list(ix["vec_hechos"] @ q))
    h_bm = _puestos(ix["bm25_hechos"].puntuar(pregunta), minimo=0)
    h_bfs = _puestos([-dist.get(h["nodo"], lejos) - h_cos[i] / 1e6 for i, h in enumerate(hechos)], minimo=-lejos)
    return {"semillas": semillas, "dist": dist, "hechos": (h_cos, h_bm, h_bfs), "entidades": (e_cos, e_bm, e_bfs)}


def contexto(pregunta, part, traza=False):
    ix = indice(part)
    G, hechos, entidades = ix["G"], ix["hechos"], ix["entidades"]
    r = buscar(pregunta, part)
    orden_h, pts_h = rrf(*r["hechos"])
    orden_e, pts_e = rrf(*r["entidades"])
    cab_h = ("These are the most relevant facts and their valid date ranges (the period in which the ADR that "
             "states the fact was in force).\nformat: FACT (Date range: from - to)\n<FACTS>")
    cab_e = "</FACTS>\nThese are the most relevant entities.\nformat: ENTITY_NAME: entity summary\n<ENTITIES>"
    fin = "</ENTITIES>"
    total = n_tokens("\n".join((cab_h, cab_e, fin))) + 3
    lin_h, lin_e, usados = [], [], []
    cab_adr = lambda a: f"Facts stated in {_repo(G, a)}/{_f(G, a)}:"  # noqa: E731
    for i in orden_h[:K]:
        linea = f"{hechos[i]['texto']} (Date range: {_rango_hecho(G, hechos[i])})"
        a = hechos[i]["adr"]
        t = n_tokens(linea) + 1 + (0 if a in usados else n_tokens(cab_adr(a)) + 1)   # la cabecera del grupo tambien cuenta
        if total + t > B:
            continue
        lin_h.append((i, linea))
        total += t
        usados.append(a)
    # los hechos se escriben agrupados por el ADR que los afirma, para que no se mezclen los de ADR vecinos;
    # los grupos van en el orden de su hecho mejor situado y, dentro de cada grupo, se conserva el orden de la fusion
    grupos = {}
    for i, linea in lin_h:
        grupos.setdefault(hechos[i]["adr"], []).append(linea)
    bloque_h = [x for a, ls in grupos.items() for x in (cab_adr(a), *ls)]
    for i in orden_e[:K]:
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
        return ctx, usados, len(hechos) + len(entidades), {**r, "orden_h": orden_h, "pts_h": pts_h, "orden_e": orden_e,
                                                              "pts_e": pts_e, "lin_h": lin_h, "lin_e": lin_e}
    return ctx, usados, len(hechos) + len(entidades)
