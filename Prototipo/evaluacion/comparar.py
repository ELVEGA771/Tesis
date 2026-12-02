"""Comparacion RAG vs grafo (A8, bloques 2 y 3) sobre datos/consultas_protocolo.jsonl.

Metricas: exactitud por CQ; CQ2 con P/R/F1 sobre el conjunto de alternativas; CQ5P con P/R/F1
de la deteccion de reemplazo (respuesta yes).

    python comparar.py --particion prueba [--condicion rag|rag_repo|grafo|jerarquico] [--limite N]
    python comparar.py --particion prueba --resumen

Todas las condiciones comparten modelo (Qwen3-4B, temperatura 0), preguntas, prompt de
respuesta y presupuesto de contexto B; solo cambia como se arma el contexto:

  rag         rag.recuperar(): fragmentos por seccion de los ADR de la particion, por similitud,
              hasta llenar B.
              La cabecera de cada fragmento lleva la fecha de registro de git (la misma
              que ve el grafo), para que la representacion sea la unica variable.
  rag_repo    igual, pero solo con fragmentos del repositorio que nombra la pregunta.
  *_sin_fecha ablacion: rag y rag_repo sin la fecha de registro en la cabecera.
  grafo       (plano) union de los grafos del pipeline de la particion (datos/grafos/<particion>/).
              Cada ADR se serializa como una ficha (decision, estado, fecha de registro,
              alternativas y relaciones declaradas). Semillas: las fichas mas parecidas a la
              pregunta con el mismo embebedor (bge-base-en-v1.5); se anaden sus vecinos a
              un salto por relaciones y se llenan B tokens en ese orden.
  jerarquico  recorre el grafo de arriba abajo: repositorio -> cadena -> ADR. El nivel cadena
              (tema = cadena de reemplazo) se calcula con las relaciones supersedes/amends;
              cada cadena tiene una ficha con sus miembros por fecha y la decision vigente.
              Se comparan solo las cadenas del repositorio de la pregunta y, dentro de cada
              cadena, entran primero los ADR vigentes y luego del mas reciente al mas antiguo.

rag_repo y jerarquico usan el mismo filtro por repositorio, asi que la diferencia entre
ambas sale de la cadena y la vigencia, no del filtro.

Salida: datos/respuestas/<particion>_<condicion>.jsonl (respuesta, acierto, ADR citados,
candidatos comparados, segundos de recuperacion y de generacion, tokens) y, con --resumen,
la tabla por CQ.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from functools import lru_cache

import networkx as nx

from comun import B, DATOS, MODELO, OPCIONES, OLLAMA, TESIS, manifiesto, n_tokens, particion, texto_adr

sys.path.insert(0, str(TESIS / "Ontologia" / "outputs" / "esquema_v1_1"))
import consultas as C  # noqa: E402

ESTADOS = ["proposed", "accepted", "rejected", "deprecated", "superseded", "amended", "not_existing", "unknown"]
FORMATO = {
    "CQ3": f"\"answer\" is one of {ESTADOS}.",
    "CQ7": f"\"answer\" is one of {ESTADOS}; use not_existing if the ADR had not been written yet on that date.",
    "CQ5": "\"answer\" is a list of ADR file names (e.g. [\"0007-foo.md\"]), or \"none\" if no ADR supersedes it.",
    "CQ8": "\"answer\" is a list with the file name(s) of the ADR whose decision is currently in force.",
    "CQ2": "\"answer\" is a list with the names of the alternatives (options) that were considered, "
           "or \"none\" if the ADR does not list any option.",
    "CQ5P": "\"answer\" is \"yes\" or \"no\".",
    "CQJ": "\"answer\" is an object {\"chosen\": name of the option that was chosen, "
           "\"reasons\": [the reasons given in the context, quoted]}.",
}
# pregunta de porque -> la condicion jerarquico baja a las hojas (justificacion, argumentos, drivers)
POR_QUE = re.compile(r"\b(why|reasons?|pros?|cons?|advantages?|disadvantages?|better|worse|trade-?offs?|"
                     r"chosen over|instead of)\b", re.I)
VACIAS = {"the", "and", "with", "for", "use", "using", "option", "over", "why", "was", "chosen", "into",
          "from", "that", "this", "our", "all", "do", "an", "a", "of", "to", "in", "is", "it", "be", "by", "or"}
SISTEMA = ("You answer questions about Architecture Decision Records (ADR) using ONLY the given context. "
           "If the context does not contain the answer, use \"unknown\". Reply with a JSON object "
           "{\"answer\": ..., \"adr\": [file names of the ADRs that support the answer]}.")


# --- condicion grafo -------------------------------------------------------------
@lru_cache
def grafo(part):
    gs = []
    for f in sorted((DATOS / "grafos" / part).glob("*.json")):
        gs.append(nx.node_link_graph(json.load(open(f, encoding="utf-8"))["grafo"],
                                     directed=True, multigraph=True, edges="links"))
    return nx.compose_all(gs)


def _rel_por_adr(G):
    """{adr: [(texto, otro_adr)]} desde las RelationshipStatement (en los dos extremos)."""
    out = {}
    for n, d in G.nodes(data=True):
        if d.get("type") != "RelationshipStatement":
            continue
        tipo = (C._out(G, n, "relationType") or ["reltype_?"])[0].removeprefix("reltype_")
        src, dst = C._in(G, n, "sourceADR"), C._in(G, n, "targetADR")
        if not src or not dst:
            continue
        s, t = src[0], dst[0]
        fs, ft = G.nodes[s].get("fileName", s), G.nodes[t].get("fileName", t)
        out.setdefault(s, set()).add((f"{fs} {tipo} {ft}", t))
        out.setdefault(t, set()).add((f"{fs} {tipo} {ft}", s))
    return out


@lru_cache
def fichas(part):
    G = grafo(part)
    rels = _rel_por_adr(G)
    out = {}
    for a in C.adrs(G):
        d1, est = C.cq1_decision(G, a), C.cq3_estado(G, a)
        alts = C.cq2_alternativas(G, a)
        lineas = [f"ADR {d1['repositorio']}/{G.nodes[a]['fileName']} — \"{G.nodes[a].get('title', '')}\"",
                  f"  registered: {est['fecha_registro'] or 'unknown'}",
                  f"  status: {est['normalizado'] or 'unknown'} (declared: {est['literal'] or '-'})",
                  f"  decision: {d1['decision'] or '-'}"]
        if alts:
            lineas.append("  alternatives: " + "; ".join(x["alternativa"] + (" [chosen]" if x["elegida"] else "")
                                                          for x in alts))
        for txt, _ in sorted(rels.get(a, ())):
            lineas.append(f"  relation: {txt}")
        out[a] = {"texto": "\n".join(lineas), "vecinos": sorted({o for _, o in rels.get(a, ())})}
    return out


@lru_cache
def _vec_fichas(part):
    from rag import _emb
    f = fichas(part)
    claves = list(f)
    return claves, _emb().encode([f[k]["texto"] for k in claves], normalize_embeddings=True)


def contexto_grafo(pregunta, part, semillas=5):
    from rag import INSTRUCCION, _emb
    f = fichas(part)
    claves, M = _vec_fichas(part)
    q = _emb().encode([INSTRUCCION + pregunta], normalize_embeddings=True)[0]
    orden = [claves[i] for i in (M @ q).argsort()[::-1]]
    cola = []
    for a in orden[:semillas]:
        for x in [a, *f[a]["vecinos"]]:
            if x in f and x not in cola:
                cola.append(x)
    cola += [a for a in orden if a not in cola]
    piezas, total, usados = [], 0, []
    for a in cola:
        t = n_tokens(f[a]["texto"]) + 2
        if total + t > B:
            continue
        piezas.append(f[a]["texto"])
        total += t
        usados.append(a)
    return "\n\n".join(piezas), usados, len(claves)


# --- condicion jerarquico: repositorio -> cadena -> ADR ----------------------------
def _repos(part):
    return sorted({r["repo"] for r in manifiesto() if particion()[f"{r['repo']}|{r['filename']}"] == part})


def repo_de(pregunta, part):
    """Repositorio que nombra la pregunta (el mas largo si hay varios), o None."""
    hits = [r for r in _repos(part) if r.lower() in pregunta.lower()]
    return max(hits, key=len) if hits else None


@lru_cache
def cadenas(part):
    """Nivel intermedio de la jerarquia: cadenas de reemplazo/enmienda dentro de cada repositorio
    (tema = cadena de reemplazo, decision de la v1.0). Un ADR sin relaciones es una cadena de uno.
    Vigente = miembro que ningun otro miembro reemplaza."""
    G, f = grafo(part), fichas(part)
    sup = C._declaraciones(G, "reltype_supersedes")
    H = nx.Graph()
    H.add_nodes_from(f)
    H.add_edges_from(p for p in [*sup, *C._declaraciones(G, "reltype_amends")] if p[0] in f and p[1] in f)
    fecha = lambda a: G.nodes[a].get(C.FECHA) or "9999"  # noqa: E731  (sin fecha al final)
    out = []
    for comp in nx.connected_components(H):
        miembros = sorted(comp, key=lambda a: (fecha(a), a))
        reemplazados = {a for (n, a) in sup if n in comp and a in comp}
        vigentes = [a for a in miembros if a not in reemplazados]
        repo = C.cq1_decision(G, miembros[0])["repositorio"]
        lineas = [f"CHAIN in {repo} — {len(miembros)} ADR(s), current decision: "
                  + ", ".join(G.nodes[v]["fileName"] for v in vigentes)]
        for a in miembros:
            nuevos = sorted(G.nodes[n]["fileName"] for (n, x) in sup if x == a and n in comp)
            lineas.append(f"  {G.nodes[a]['fileName']} (registered {G.nodes[a].get(C.FECHA) or 'unknown'})"
                          + (f" -> superseded by {', '.join(nuevos)}" if nuevos else "")
                          + ("  [CURRENT]" if a in vigentes else ""))
        # importancia dentro de la cadena: vigentes primero, luego del mas reciente al mas antiguo
        orden = vigentes + sorted((a for a in miembros if a not in vigentes), key=fecha, reverse=True)
        out.append({"repo": repo, "texto": "\n".join(lineas), "orden": orden,
                    "buscar": "\n".join(lineas + [f[a]["texto"] for a in miembros])})
    return out


@lru_cache
def _vec_cadenas(part):
    from rag import _emb
    return _emb().encode([c["buscar"] for c in cadenas(part)], normalize_embeddings=True)


def _pal(s):
    """Palabras de contenido de un nombre o de una pregunta."""
    return {w for w in re.sub(r"[^a-z0-9.#+]+", " ", (s or "").lower()).split() if len(w) > 1} - VACIAS


@lru_cache
def _alternativas(part):
    G = grafo(part)
    return [(n, C._in(G, n, "considersAlternative")[0], d.get("alternativeName", ""))
            for n, d in G.nodes(data=True) if d.get("type") == "Alternative" and C._in(G, n, "considersAlternative")]


def nombradas(pregunta, part):
    """Entrada por nombre: {adr: {alternativa: puntuacion}} con las alternativas cuyo nombre aparece en
    la pregunta (puntuacion = palabras del nombre presentes / min(palabras del nombre, 5) >= 0.6; el
    tope de 5 es para los nombres largos, que la pregunta suele abreviar)."""
    q = _pal(pregunta)
    out = {}
    for n, a, nombre in _alternativas(part):
        p = _pal(nombre)
        if p and (s := min(1.0, len(p & q) / min(len(p), 5))) >= 0.6:
            out.setdefault(a, {})[n] = s
    return out


def detalle(G, a, nombradas_adr=()):
    """Hojas de un ADR para una pregunta de porque, por importancia: justificacion, argumentos de las
    alternativas nombradas en la pregunta, drivers, resto de argumentos y consecuencias."""
    ev = lambda x: G.nodes[x].get("evidenceText", "")  # noqa: E731
    signo = {"ProArgumentStatement": "pro", "ConArgumentStatement": "con", "NeutralArgumentStatement": "neutral"}
    elegida = set(C._out(G, a, "selectsAlternative"))

    def args(alt):
        return [f"  {signo.get(G.nodes[x].get('type'), 'argument')} of \"{G.nodes[alt]['alternativeName']}\": {ev(x)}"
                for x in C._out(G, alt, "argumentAlternative")]
    alts = sorted(C._out(G, a, "considersAlternative"), key=lambda x: (x not in nombradas_adr, x not in elegida))
    con_alt = {x for alt in alts for x in C._out(G, alt, "argumentAlternative")}
    lineas = [f"WHY — {G.nodes[a]['fileName']}"
              + "".join(f" (chosen: \"{G.nodes[e]['alternativeName']}\")" for e in elegida)]
    lineas += [f"  justification: {ev(x)}" for x in C._out(G, a, "hasJustificationStatement")]
    lineas += [l for alt in alts if alt in nombradas_adr for l in args(alt)]
    lineas += [f"  decision driver: {ev(x)}" for x in C._out(G, a, "hasDecisionDriverStatement")]
    lineas += [l for alt in alts if alt not in nombradas_adr for l in args(alt)]
    lineas += [f"  argument: {ev(x)}" for x in C._out(G, a, "hasArgumentStatement") if x not in con_alt]
    lineas += [f"  consequence ({G.nodes[x].get('type', '').removesuffix('ConsequenceStatement').lower()}): {ev(x)}"
               for x in C._out(G, a, "hasConsequenceStatement")]
    return lineas


def contexto_jerarquico(pregunta, part):
    """Busqueda de arriba abajo, en el mismo presupuesto B:
      1. entrada: el repositorio que nombra la pregunta y, si nombra opciones, los ADR que las
         consideran (entrada por nombre; los que consideran varias, primero: interseccion);
      2. cadenas del repositorio: primero las que contienen esos ADR, luego por similitud;
      3. en cada cadena, su ficha y las de sus ADR por importancia (vigentes primero);
      4. solo si es una pregunta de porque, se baja a las hojas (detalle) y solo en los ADR de
         entrada (o, si no se nombro ninguna opcion, en los de la primera cadena).
    Devuelve (contexto, ADR usados, cadenas comparadas por similitud)."""
    from rag import INSTRUCCION, _emb
    G, f = grafo(part), fichas(part)
    cs, M = cadenas(part), _vec_cadenas(part)
    repo = repo_de(pregunta, part)
    nom = {a: s for a, s in nombradas(pregunta, part).items()
           if repo is None or C.cq1_decision(G, a)["repositorio"] == repo}
    peso = {a: sum(sorted(s.values(), reverse=True)[:2]) for a, s in nom.items()}
    idx = [i for i, c in enumerate(cs) if repo is None or c["repo"] == repo]
    q = _emb().encode([INSTRUCCION + pregunta], normalize_embeddings=True)[0]
    idx.sort(key=lambda i: (-max(peso.get(a, 0) for a in cs[i]["orden"]), -float(M[i] @ q)))
    porque = bool(POR_QUE.search(pregunta))
    hojas = set(nom) if nom else set(cs[idx[0]]["orden"]) if idx else set()
    piezas, total, usados = [], 0, []

    def meter(texto):
        nonlocal total
        t = n_tokens(texto) + 2
        if total + t > B:
            return False
        piezas.append(texto)
        total += t
        return True

    if nom:      # resumen de la entrada por nombre: en que ADR aparece cada opcion y si se eligio
        meter("OPTIONS NAMED IN THE QUESTION:\n" + "\n".join(
            f"  \"{G.nodes[n]['alternativeName']}\" considered in {G.nodes[a]['fileName']}"
            + (" (chosen)" if n in C._out(G, a, "selectsAlternative") else "")
            for a in sorted(nom, key=lambda x: -peso[x]) for n in nom[a]))
    for i in idx:
        meter(cs[i]["texto"])
        for a in cs[i]["orden"]:
            if meter(f[a]["texto"]):
                usados.append(a)
            if porque and a in hojas:
                lineas = detalle(G, a, nom.get(a, {}))
                bloque = [lineas[0]]
                for linea in lineas[1:]:   # linea a linea, para que lo importante entre aunque no quepa todo
                    if total + n_tokens("\n".join(bloque + [linea])) + 2 <= B:
                        bloque.append(linea)
                if len(bloque) > 1:
                    meter("\n".join(bloque))
    return "\n\n".join(piezas), usados, len(idx)


# --- condicion rag -----------------------------------------------------------------
@lru_cache
def _n_fragmentos(repos):
    import rag
    return len(rag._col().get(where={"repo": {"$in": list(repos)}}, include=[])["ids"])


@lru_cache
def fechas_registro():
    """{(repo, fichero): fecha del primer commit} (fechas_git.csv), la misma fecha que llevan las fichas del grafo."""
    import csv
    from comun import CORPUS
    return {(r["repo"], r["filename"]): r["fecha_registro"]
            for r in csv.DictReader(open(CORPUS / "fechas_git.csv", encoding="utf-8"))}


def contexto_rag(pregunta, part, por_repo=False, con_fecha=True):
    """por_repo=True: mismo filtro por repositorio que la condicion jerarquico.
    con_fecha=True: la cabecera de cada fragmento lleva la fecha de registro de git, que el grafo
    tambien ve; sin ella el RAG no puede responder las CQ7 cuyo ADR no escribe la fecha (ablacion)."""
    import rag
    repos = _repos(part)
    if por_repo and (r := repo_de(pregunta, part)):
        repos = [r]
    q = rag._emb().encode([rag.INSTRUCCION + pregunta], normalize_embeddings=True)[0].tolist()
    r = rag._col().query(query_embeddings=[q], n_results=50, where={"repo": {"$in": repos}})
    piezas, total, usados = [], 0, []
    for doc, meta in zip(r["documents"][0], r["metadatas"][0]):
        fecha = f" · registered: {fechas_registro().get((meta['repo'], meta['filename'])) or 'unknown'}" if con_fecha else ""
        pieza = f"[{meta['repo']}/{meta['filename']} · {meta['seccion']}{fecha}]\n{doc}"
        t = n_tokens(pieza) + 2
        if total + t > B:
            continue
        piezas.append(pieza)
        total += t
        usados.append(meta["filename"])
    return "\n\n".join(piezas), usados, _n_fragmentos(tuple(repos))


CONTEXTO = {"rag": contexto_rag, "rag_repo": lambda p, part: contexto_rag(p, part, por_repo=True),
            "grafo": contexto_grafo, "jerarquico": contexto_jerarquico,
            # recuperacion al estilo de Zep (busqueda + reordenamiento + constructor); rediseno del 2026-11-11
            "zep": lambda p, part: __import__("recuperar_zep").contexto(p, part),
            # ablacion: el RAG sin la fecha de registro en la cabecera
            "rag_sin_fecha": lambda p, part: contexto_rag(p, part, con_fecha=False),
            "rag_repo_sin_fecha": lambda p, part: contexto_rag(p, part, por_repo=True, con_fecha=False)}


# --- respuesta y puntuacion --------------------------------------------------------
def responder(pregunta, cq, ctx):
    import urllib.request
    cuerpo = {"model": MODELO, "stream": False, "options": OPCIONES, "format": "json", "messages": [
        {"role": "system", "content": SISTEMA},
        {"role": "user", "content": f"Context:\n{ctx}\n\nQuestion: {pregunta}\n{FORMATO[cq]}"}]}
    req = urllib.request.Request(OLLAMA, json.dumps(cuerpo).encode(), {"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=600) as r:
        resp = json.load(r)
    seg = time.perf_counter() - t0
    txt = resp["message"]["content"]
    m = re.search(r"\{.*\}", txt, re.S)          # a veces llega dentro de ```json ... ```
    try:
        out = json.loads(m.group(0) if m else txt)
    except json.JSONDecodeError:
        out = {"answer": txt, "adr": []}
    return out, seg, resp.get("prompt_eval_count"), resp.get("eval_count")


def _ficheros(x):
    if isinstance(x, str):
        x = [] if x.strip().lower() in ("none", "unknown", "") else [x]
    out = set()
    for s in x or []:
        m = re.search(r"([\w.\-]+?)(\.md)?$", str(s).strip().split("/")[-1])
        if m:
            out.add(m.group(1).lower() + ".md")
    return out


def _nombres(x):
    if isinstance(x, str):
        x = [] if x.strip().lower() in ("none", "unknown", "") else [x]
    return [str(n) for n in x or [] if str(n).strip()]


def conjunto(esp, ans):
    """(aciertos, predichas, esperadas) entre dos listas de nombres de alternativas, emparejando uno a
    uno (voraz) cuando al menos la mitad de las palabras del nombre mas corto estan en el otro."""
    e, r = _nombres(esp), _nombres(ans)
    libres, tp = list(range(len(r))), 0
    for x in e:
        px = _pal(x)
        for j in libres:
            py = _pal(r[j])
            if px and py and len(px & py) / min(len(px), len(py)) >= 0.5:
                libres.remove(j)
                tp += 1
                break
    return tp, len(r), len(e)


def acierto(q, ans):
    esp = q["esperada"]
    if q["cq"] == "CQ5P":
        return str(ans).strip().lower().rstrip(".") == esp
    if q["cq"] == "CQ2" and esp != "none":
        tp, npred, ngold = conjunto(esp, ans)
        return tp == npred == ngold
    if q["cq"] == "CQJ":      # la opcion elegida: al menos la mitad de las palabras del nombre esperado
        elegida = ans.get("chosen", "") if isinstance(ans, dict) else str(ans or "")
        p = _pal(esp)
        return bool(p) and len(p & _pal(elegida)) / len(p) >= 0.5
    if q["cq"] in ("CQ3", "CQ7"):
        return str(ans).strip().lower().replace(" ", "_") == esp
    if esp == "none":
        # "none", [] o ["none"]: Qwen suele devolver la abstencion dentro de una lista. Aceptar ["none"]
        # es una correccion del 2026-11-11, posterior a la corrida de prueba; resumen() informa las dos cifras.
        vals = [ans] if isinstance(ans, str) else ans
        return isinstance(vals, list) and all(isinstance(x, str) and x.strip().lower() == "none" for x in vals)
    return _ficheros(ans) == _ficheros(esp)


CONSULTAS = {"protocolo": ("consultas_protocolo.jsonl", ""), "porque": ("consultas_porque.jsonl", "_porque")}


def cobertura(ctx, razones):
    """Fraccion de las razones del gold que estan en el contexto (alineadas con anclar, umbral UMBRAL_ANCLA)."""
    from pipeline import anclar
    return sum(anclar(ctx, r)[0] is not None for r in razones) / len(razones)


def _limpia(s):
    """Sin enlaces Markdown, comillas ni la etiqueta que pone el contexto del grafo ('decision driver: ...')."""
    s = re.sub(r"\[([^\]]*)\](\([^)]*\)|\[[^\]]*\])", r"\1", str(s))
    s = re.sub(r"^\s*(justification|decision driver|pro|con|neutral|argument|consequence)\b[^:]{0,40}:\s*", "", s, flags=re.I)
    return s.strip(" \t\n\"'“”‘’.…")


def puntuar_razones(q, ans):
    """Razones de la respuesta (answer.reasons) frente al gold y al ADR. Devuelve (cubiertas, amplia,
    fundamentadas, n):
      cubiertas      fraccion de razones del gold que la respuesta cita: alguna razon de la respuesta esta
                     dentro de la del gold o la contiene (anclar en los dos sentidos);
      amplia         1 si la respuesta cita al menos una razon del gold o un decision driver del gold
                     (los drivers son criterios validos aunque el anotador no los marcara como razon);
      fundamentadas  fraccion de razones de la respuesta que aparecen en el texto del ADR (no inventadas);
                     None si la respuesta no da razones.
    Una paráfrasis no cuenta: se pide citar el contexto, y así la medida es determinista."""
    from pipeline import anclar
    rs = ans.get("reasons", []) if isinstance(ans, dict) else []
    rs = [x for x in (_limpia(r) for r in ([rs] if isinstance(rs, str) else rs or [])) if x]
    gold = [_limpia(g) for g in q["razones"]]
    cita = lambda g: any(anclar(g, r)[0] or anclar(r, g)[0] for r in rs)  # noqa: E731
    cubiertas = sum(map(cita, gold)) / len(gold)
    amplia = float(any(cita(g) for g in gold + [_limpia(d) for d in q.get("drivers", [])]))
    texto = _limpia(texto_adr(q["repo"], q["respaldo"][0]))
    fundadas = sum(anclar(texto, r)[0] is not None for r in rs) / len(rs) if rs else None
    return cubiertas, amplia, fundadas, len(rs)


def correr(part, cond, limite, consultas="protocolo"):
    fichero, sufijo = CONSULTAS[consultas]
    qs = [json.loads(l) for l in open(DATOS / fichero, encoding="utf-8")]
    qs = [q for q in qs if q["particion"] == part][:limite]
    sal = DATOS / "respuestas"
    sal.mkdir(exist_ok=True)
    f = sal / f"{part}_{cond}{sufijo}.jsonl"
    # una respuesta guardada solo vale si la pregunta no cambio (p. ej. al regenerar las fechas de CQ7)
    vigentes = {q["id"]: (q["pregunta"], q["esperada"]) for q in qs}
    hechas = {r["id"] for r in map(json.loads, open(f, encoding="utf-8")) if r["id"] in vigentes
              and (r.get("pregunta"), r["esperada"]) == vigentes[r["id"]]} if f.exists() else set()
    CONTEXTO[cond]("warm-up", part)   # carga modelos antes de medir
    for q in qs:
        if q["id"] in hechas:
            continue
        t0 = time.perf_counter()
        ctx, usados, comparados = CONTEXTO[cond](q["pregunta"], part)
        t_rec = time.perf_counter() - t0
        out, t_gen, tin, tout = responder(q["pregunta"], q["cq"], ctx)
        ok = acierto(q, out.get("answer"))
        citados = _ficheros(out.get("adr"))
        fila = {"id": q["id"], "pregunta": q["pregunta"], "cq": q["cq"], "abstencion": q["abstencion"], "condicion": cond,
                "respuesta": out.get("answer"), "esperada": q["esperada"], "acierto": ok,
                "citados": sorted(citados), "respaldo": q["respaldo"],
                "respaldo_en_contexto": sum(1 for r in q["respaldo"]
                                            if any(r == (u if u.endswith(".md") else
                                                         grafo(part).nodes[u]["fileName"]) for u in usados)),
                "comparados": comparados,   # candidatos contra los que se comparo la pregunta
                "seg_recuperacion": round(t_rec, 3), "seg_generacion": round(t_gen, 3),
                "tokens_contexto": n_tokens(ctx), "tokens_entrada": tin, "tokens_salida": tout}
        if q["cq"] == "CQ2" and q["esperada"] != "none":
            fila["conjunto"] = conjunto(q["esperada"], out.get("answer"))   # (aciertos, predichas, esperadas)
        if "razones" in q:
            fila["cobertura_razones"] = round(cobertura(ctx, q["razones"]), 3)
            cub, amp, fund, n = puntuar_razones(q, out.get("answer"))
            fila.update(razones_cubiertas=round(cub, 3), razon_valida_amplia=amp,
                        razones_fundamentadas=fund and round(fund, 3), n_razones=n)
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(fila, ensure_ascii=False) + "\n")
        print(f"{'OK ' if ok else '-- '} {cond:<5} {q['id']:<8} esperada={q['esperada']} respuesta={out.get('answer')}")


def resumen(part, consultas="protocolo"):
    import statistics as st
    for cond in CONTEXTO:
        f = DATOS / "respuestas" / f"{part}_{cond}{CONSULTAS[consultas][1]}.jsonl"
        if not f.exists():
            continue
        rs = [json.loads(l) for l in open(f, encoding="utf-8")]
        vig = {q["id"]: q["pregunta"] for q in map(json.loads, open(DATOS / CONSULTAS[consultas][0], encoding="utf-8"))}
        rs = list({r["id"]: r for r in rs if vig.get(r["id"]) == r.get("pregunta", vig.get(r["id"]))}.values())
        # se vuelve a puntuar la respuesta guardada con acierto() actual; el campo "acierto" del fichero
        # conserva la puntuacion con la que se corrio (antes de aceptar ["none"])
        original = sum(r["acierto"] for r in rs)
        for r in rs:
            r["acierto"] = acierto(r, r["respuesta"])
        print(f"\n{cond.upper()} · {part} · {consultas} · {len(rs)} consultas")
        grupos = {}
        for r in rs:
            grupos.setdefault((r["cq"], r["abstencion"]), []).append(r)
        for (cq, ab), g in sorted(grupos.items()):
            print(f"  {cq} {'abst.' if ab else '     '} exactitud {sum(r['acierto'] for r in g)}/{len(g)}")
        c2 = [r["conjunto"] for r in rs if "conjunto" in r]
        if c2:
            a, pr, g = (sum(x[i] for x in c2) for i in range(3))
            P, Rc = (a / pr if pr else 0), (a / g if g else 0)
            print(f"  CQ2 alternativas (micro): P={P:.2f} R={Rc:.2f} F1={2 * P * Rc / (P + Rc) if P + Rc else 0:.2f}")
        c5 = [r for r in rs if r["cq"] == "CQ5P"]
        if c5:
            si = lambda r: str(r["respuesta"]).strip().lower().rstrip(".") == "yes"  # noqa: E731
            tp5 = sum(si(r) and r["esperada"] == "yes" for r in c5)
            P, Rc = tp5 / max(1, sum(map(si, c5))), tp5 / max(1, sum(r["esperada"] == "yes" for r in c5))
            print(f"  CQ5P deteccion de reemplazo: P={P:.2f} R={Rc:.2f} F1={2 * P * Rc / (P + Rc) if P + Rc else 0:.2f}")
        tp = sum(len(set(r["citados"]) & set(r["respaldo"])) for r in rs)
        npred, ngold = sum(len(r["citados"]) for r in rs), sum(len(r["respaldo"]) for r in rs)
        print(f"  total exactitud {sum(r['acierto'] for r in rs)}/{len(rs)} = {sum(r['acierto'] for r in rs) / len(rs):.2f}"
              f"  (puntuacion de la corrida, sin aceptar [\"none\"]: {original}/{len(rs)})")
        print(f"  trazabilidad (ADR citados vs respaldo): P={tp / npred if npred else 0:.2f} R={tp / ngold if ngold else 0:.2f}")
        print(f"  respaldo presente en el contexto: {sum(r['respaldo_en_contexto'] for r in rs)}/{ngold}")
        print(f"  latencia media: recuperacion {st.mean(r['seg_recuperacion'] for r in rs):.2f}s, "
              f"generacion {st.mean(r['seg_generacion'] for r in rs):.2f}s; "
              f"tokens de contexto medios {st.mean(r['tokens_contexto'] for r in rs):.0f}")
        if all("comparados" in r for r in rs):
            print(f"  candidatos comparados por pregunta (media): {st.mean(r['comparados'] for r in rs):.1f}")
        if all("cobertura_razones" in r for r in rs):
            print(f"  razones del gold presentes en el contexto (media): {st.mean(r['cobertura_razones'] for r in rs):.2f}")
            qs = {q["id"]: q for q in map(json.loads, open(DATOS / CONSULTAS[consultas][0], encoding="utf-8"))}
            p = [puntuar_razones(qs[r["id"]], r["respuesta"]) for r in rs]   # desde la respuesta guardada
            fund = [x[2] for x in p if x[2] is not None]
            print(f"  razones del gold citadas en la respuesta (media): {st.mean(x[0] for x in p):.2f}")
            print(f"  respuestas con al menos una razon valida (gold + drivers): {int(sum(x[1] for x in p))}/{len(p)}")
            print(f"  razones de la respuesta fundamentadas en el ADR: "
                  f"{st.mean(fund) if fund else 0:.2f} ({len(fund)}/{len(p)} respuestas con razones, "
                  f"{st.mean(x[3] for x in p):.1f} razones de media)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="prueba")
    ap.add_argument("--condicion", choices=[*CONTEXTO, "todas"], default="todas")
    ap.add_argument("--consultas", choices=list(CONSULTAS), default="protocolo")
    ap.add_argument("--limite", type=int)
    ap.add_argument("--resumen", action="store_true")
    a = ap.parse_args()
    if not a.resumen:
        for cond in (list(CONTEXTO) if a.condicion == "todas" else [a.condicion]):
            correr(a.particion, cond, a.limite, a.consultas)
    resumen(a.particion, a.consultas)


if __name__ == "__main__":
    main()
