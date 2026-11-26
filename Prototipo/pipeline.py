"""Pipeline de construccion del grafo (A5 + A6): nodos en LangGraph, al estilo de KGGen.

    python pipeline.py --particion desarrollo [--limite N] [--adr repo|archivo.md] [--rehacer]

  1. extraer_entidades  (Qwen)   todas las entidades del ADR con su evidencia: context, problem,
                                 decision drivers, alternatives, arguments, consequences,
                                 justification, confirmation, participants, additional info,
                                 decision y status. Sin enlaces entre ellas.
  2. anclar             (codigo) cada evidencia se alinea (difflib) con el fragmento literal mas
                                 parecido del ADR; si la similitud >= UMBRAL_ANCLA se sustituye por
                                 el literal, si no la entidad queda pendiente. Una alternativa cuya
                                 evidencia no nombra la opcion tambien queda pendiente. Cada entidad
                                 aceptada recibe un id (alt1, arg2, dec1...). En los reintentos aplica
                                 ademas las correcciones: reemplazar (replaces) y eliminar (remove).
  3. extraer_relaciones (Qwen)   recibe el texto y la lista de entidades YA ANCLADAS con su id y
                                 enlaza por id: alternativa elegida por la decision, alternativa de
                                 cada argumento, valor normalizado del estado y relaciones declaradas
                                 con otros ADR (estas con evidencia, que tambien se ancla).
  4. escribir           (codigo) entidades y relaciones se traducen a filas de la hoja de anotacion y
                                 se construyen con csv_a_grafo.construir(): el grafo del pipeline y el
                                 gold salen del mismo codigo
  5. validar            (codigo) conformidad.py (esquema, integridad, fundamentacion)
     -> si hay pendientes o errores y quedan intentos (max. 3) va a
  6. corregir           (Qwen)   recibe las entidades y relaciones con su id, los pendientes y los
                                 errores (patron Reflexion); corrige reemplazando o eliminando por id,
                                 no anadiendo, y vuelve a 2. Al agotar los intentos, los pendientes se
                                 descartan.

La separacion entidades -> relaciones sigue a KGGen (Mo et al., 2025, sec. 4.1): "Given the
source text and entities list, the second step outputs a list of subject-predicate-object
relations"; aqui los extremos de cada relacion son ids de entidades ya verificadas, de modo
que una relacion no puede apuntar a una entidad que el anclaje descarto.

Todo lo que lee Qwen esta en ingles, como los ADR: mensaje de sistema, peticiones, nombres
y descripciones de funciones y parametros, valores de los enum y mensajes de error. Los
errores del validador (que nombran columnas de la hoja o propiedades del esquema) se
reescriben en terminos de las funciones que Qwen conoce y del id afectado (_para_qwen).
La version con instrucciones en espanol se conserva en pipeline_2026-10-22_pre_ingles.py.bak
y sus salidas en datos/grafos/*_v1_es. La version anterior a KGGen (extraer -> decidir ->
anclar, con enlaces por nombre) produjo datos/grafos/desarrollo.

Qwen no escribe en el grafo directamente: emite llamadas a funciones con esquema
fijo cuyos vocabularios (estados, tipos de relacion) salen del esquema v1.1.
El tema (CQ4/CQ8) no se extrae aqui: es un paso de asignacion posterior.
Salida: datos/grafos/<particion>/<adr>.json, registros/pipeline.jsonl (tokens y
segundos por llamada) y datos/corridas/<particion>.jsonl (resumen por ADR).

Checkpointing (planificacion, fase 3): LangGraph guarda el estado tras cada nodo en
datos/checkpoints/<particion>.sqlite, con un hilo (thread_id) por ADR. Reanudable en dos
niveles: los ADR que ya tienen grafo se saltan (salvo --rehacer), y un ADR que se corto a
medias (p. ej. Ollama caido) retoma desde el ultimo nodo terminado en vez de empezar de
cero. --inspeccionar repo|archivo.md muestra el estado que dejo cada nodo, para ver en que
etapa nace un error.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import json
import re
import sqlite3
import sys
import time
from typing import TypedDict

import networkx as nx
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph

from comun import CORPUS, DATOS, TESIS, chat, manifiesto, particion, texto_adr

sys.path.insert(0, str(CORPUS / "anotacion"))
from csv_a_grafo import COLUMNAS, SIMPLES, adr_id as nodo_adr, construir  # noqa: E402
from conformidad import VOCABULARIO, comprobar  # noqa: E402  (csv_a_grafo ya lo pone en sys.path)

MAX_INTENTOS = 3
UMBRAL_ANCLA = 0.85   # similitud minima (difflib, caracteres) para sustituir una evidencia por el literal del ADR;
                      # calibrado en desarrollo con calibrar_ancla.py (antes 0.80, elegido a ojo)
ESTADOS = sorted(s.removeprefix("status_") for s in VOCABULARIO["NormalizedStatus"])
TIPOS_REL = sorted(s.removeprefix("reltype_") for s in VOCABULARIO["RelationType"])
POLARIDAD = {"positive": "positiva", "negative": "negativa", "neutral": "neutra"}   # valor para Qwen -> columna de la hoja
ROLES = ["decision-maker", "consulted", "informed"]
SENTIDO = ["this_is_source", "this_is_target"]

EV = {"type": "string", "description": "Fragment COPIED VERBATIM from the ADR (no paraphrasing) that supports this element."}


def _f(funcion, descripcion, **props):
    req = ["evidence"] + list(props)
    return {"type": "function", "function": {"name": funcion, "description": descripcion, "parameters": {
        "type": "object", "properties": {"evidence": EV, **props}, "required": req}}}


def _r(funcion, descripcion, **props):
    """Relacion entre entidades ya registradas: sin evidencia propia, los extremos son ids."""
    return {"type": "function", "function": {"name": funcion, "description": descripcion, "parameters": {
        "type": "object", "properties": props, "required": list(props)}}}


S = lambda d, enum=None: {"type": "string", "description": d, **({"enum": enum} if enum else {})}  # noqa: E731

# Descripciones resumidas del codebook (Extraccion_ADR/corpus_tesis/anotacion/codebook.md, v1.2): definicion y
# unidad de cada categoria. El codebook completo va en el mensaje de sistema (SISTEMA).
# Version anterior a este cambio: pipeline_2026-11-20_pre_codebook.py.bak (la que congela zep_congelado.json).
HERRAMIENTAS_ENTIDADES = [
    _f("context", "Current situation or background that motivates the decision. One call: the first paragraph of the "
       "Context section. A statement of need ('We need a way to ...') is context. If the section is only a question, "
       "do not call this function (use problem)."),
    _f("problem", "What the decision must resolve, stated explicitly as a question ('Which ...?', 'How might we ...?') "
       "or as a difficulty of the current situation ('X does not support Y'). One call per question or difficulty. It "
       "may lie inside the context paragraph. A statement of need is context, not problem. If none is stated, do not "
       "call this function."),
    _f("decision_driver", "Criterion listed under a Decision Drivers heading (or Drivers, Decision Criteria, Forces). "
       "One call per list item. Do not infer drivers from other sections."),
    _f("alternative", "One option that was considered (Considered Options list or described options). One call per option. "
       "If there is no list of options, do not call this function. The evidence must be the text that names THAT option.",
       name=S("Short name of the option as it appears in the ADR.")),
    _f("argument", "Pro or con of ONE specific alternative, only if the ADR states it explicitly (Pros and Cons "
       "of the Options, Good/Bad, or advantages described next to the option). One call per pro or con. A list of options "
       "without pros or cons has no arguments. Reasoning inside the decision section is justification, not argument.",
       polarity=S("positive = pro, negative = con, neutral.", list(POLARIDAD))),
    _f("consequence", "What changes, improves or costs because the decision was made, including risks. Every item under "
       "a Consequences heading (or Risks, Implications, Outcomes) is a consequence. One call per list item or paragraph; "
       "never join several list items in one evidence.",
       polarity=S("positive, negative (includes risks) or neutral.", list(POLARIDAD))),
    _f("justification", "Why the option was chosen: reasons, prior evidence ('we tested ...') and reasoning against the "
       "other options inside the decision section. One call per reason. A reason written in the decision sentence "
       "('Chosen option: X, because ...') is also recorded here, with the 'because ...' fragment as evidence."),
    _f("confirmation", "Mechanism to continuously verify compliance with the decision (Confirmation section). It almost "
       "never exists. Evidence gathered before choosing is justification; a test policy is additional_information."),
    _f("participant", "Person or team that decides, is consulted or is informed (Deciders, Consulted, Informed). Not "
       "Contributors. One call per person or team; the evidence is the name only, never the whole line.",
       name=S("Name or username of the participant."), role=S("Role.", ROLES)),
    _f("additional_information", "Everything the ADR adds about the adopted decision that is not the decision sentence, "
       "a reason or an effect: sub-decisions and details of how it is carried out (scope, parameters, rollout steps, "
       "policies), clarifying examples, conditions to revisit it, notes on how the options were considered, references "
       "and links. One call per sentence or list item; a block of link references is one call."),
    _f("decision", "The main choice adopted by the ADR. Exactly one call. The evidence is ONE sentence that states the "
       "choice ('Chosen option: ...', 'We will ...', 'Decision: ...'), never a paragraph: the reasons, effects and "
       "details that follow it are recorded with justification, consequence and additional_information.",
       summary=S("Summary of the decision in one sentence.")),
    _f("status", "Declared status of the ADR (Status line or section, e.g. 'Status: Accepted'). Almost every ADR declares one: "
       "one call, with that line as evidence.",
       literal=S("Literal as it appears, e.g. 'Accepted', 'Superseded by ADR-0011'.")),
]
FUNCIONES_ENTIDAD = [h["function"]["name"] for h in HERRAMIENTAS_ENTIDADES]
UNICAS = {"decision", "status"}        # a lo sumo una por ADR: en un reintento, la nueva reemplaza a la registrada
PREFIJO = {"context": "ctx", "problem": "prob", "decision_driver": "drv", "alternative": "alt", "argument": "arg",
           "consequence": "cons", "justification": "just", "confirmation": "conf", "participant": "part",
           "additional_information": "info", "decision": "dec", "status": "sta", "adr_relation": "rel"}

# relacion -> (parametro sujeto, funcion del sujeto, parametro objeto, funcion del objeto); una por sujeto
ENLACES = {"chosen_alternative": ("decision", "decision", "alternative", "alternative"),
           "argument_of": ("argument", "argument", "alternative", "alternative"),
           "normalized_status": ("status", "status", None, None)}
FUNCIONES_RELACION = set(ENLACES) | {"adr_relation"}


def _ids(entidades, funcion, entre=None):
    return [e["id"] for e in entidades if e["funcion"] == funcion and (entre is None or e["id"] in entre)]


def herramientas_relaciones(entidades, otros, sujetos=None, con_adr=True, reemplazo=False):
    """Funciones de relacion cuyos extremos existen. sujetos: ids que se pueden enlazar (None = todos)."""
    alts, h = _ids(entidades, "alternative"), []
    decs, args, stas = (_ids(entidades, f, sujetos) for f in ("decision", "argument", "status"))
    if decs and alts:
        h.append(_r("chosen_alternative", "Links the decision to the alternative it adopts. One call, only if the decision "
                    "adopts one of the recorded alternatives.",
                    decision=S("Id of the decision.", decs), alternative=S("Id of the adopted alternative.", alts)))
    if args and alts:
        h.append(_r("argument_of", "Links an argument to the alternative it is a pro or con of. One call per argument.",
                    argument=S("Id of the argument.", args), alternative=S("Id of the alternative.", alts)))
    if stas:
        h.append(_r("normalized_status", "Normalized value of the declared status. One call per status.",
                    status=S("Id of the status.", stas),
                    normalized=S("CURRENT normalized status. If the status says that another ADR supersedes or amends this "
                                 "one ('superseded by', 'amended by'), the value is superseded or amended, even if it also "
                                 "says accepted. 'rejected' only if the proposal itself was rejected.", ESTADOS)))
    if con_adr and otros:
        h.append(_f("adr_relation", "Relation DECLARED with another ADR of the same repository (supersedes / superseded by, "
                    "amends / amended by, related to). One call per declared relation. Do not invent relations that the text "
                    "does not declare.",
                    type=S("Relation type.", TIPOS_REL),
                    direction=S("'this_is_source' if THIS ADR supersedes/amends/relates to the other one; 'this_is_target' if "
                                "the other one supersedes/amends this one.", SENTIDO),
                    other_adr=S("File name of the other ADR, chosen from the given list.", otros)))
        if reemplazo:
            _reemplaza(h[-1], [r["id"] for r in entidades if r["funcion"] == "adr_relation"])
    return h


def _reemplaza(herramienta, ids):
    """Anade el parametro opcional `replaces` (id de lo registrado que esta llamada corrige)."""
    if ids:
        herramienta["function"]["parameters"]["properties"]["replaces"] = S(
            "Id of the recorded element that this call corrects. Omit it for a new element.", ids)
    return herramienta


CODEBOOK = CORPUS / "anotacion" / "codebook.md"


def codebook():
    """Parte operativa del codebook (desde «## General rules»): la misma que recibe Gemini."""
    t = CODEBOOK.read_text(encoding="utf-8")
    return t[t.index("## General rules"):].strip()


SISTEMA_BASE = ("You are an information extractor for Architecture Decision Records (ADR). You record each element by "
                "calling the corresponding function. Every evidence is a verbatim copy of a fragment of the ADR. "
                "If an element does not appear in the ADR, you do not call its function.")
# Codebook v1.3 (2026-11-22): el codebook define las categorias de las entidades y no dice nada de las relaciones,
# asi que solo lo reciben las llamadas que deciden categorias (extraer_entidades y corregir). extraer_relaciones
# recibe SISTEMA_BASE (la v1). Motivo, aislado en desarrollo con las mismas entidades: con el codebook en el sistema,
# Qwen invertia la direccion de DFE 0006 «superseded by 0011» (4/5 declaraciones bien); sin el, 5/5.
# Version anterior: pipeline_2026-11-22_pre_relaciones_sin_codebook.py.bak (v1.2, codebook en las tres llamadas).
SISTEMA = (SISTEMA_BASE + "\n\nFollow the codebook below. Each category of the codebook is the function of the same "
           "name, and one entry is one call.\n\n=== CODEBOOK ===\n" + codebook())
SISTEMA_RELACIONES = SISTEMA_BASE

# funcion que ve Qwen -> elemento (columna de la hoja de anotacion, igual que en el gold)
ELEMENTO = {"context": "contexto", "problem": "problema", "decision_driver": "driver", "alternative": "alternativa",
            "argument": "argumento", "consequence": "consecuencia", "justification": "justificacion",
            "confirmation": "confirmacion", "participant": "participante", "additional_information": "info_adicional",
            "decision": "decision", "status": "estado", "adr_relation": "relacion"}
FUNCION = {v: k for k, v in ELEMENTO.items()}


class Estado(TypedDict, total=False):
    repo: str
    archivo: str
    texto: str
    otros: list[str]
    registro: str                  # registros/<registro>.jsonl
    crudas: list[dict]             # llamadas del ultimo paso de extraer_entidades o corregir, aun sin anclar
    crudas_relaciones: list[dict]  # llamadas del ultimo paso de extraer_relaciones
    entidades: list[dict]          # aceptadas: {"id", "funcion", "evidence" (anclada), ...}
    relaciones: list[dict]         # aceptadas: enlaces por id y relaciones con otros ADR (con "id" y evidencia)
    nuevas: list[str]              # ids de entidades aceptadas en el ultimo anclar, aun sin enlazar
    ids_usados: list[str]          # todos los ids asignados en este ADR, tambien los eliminados
    pendientes: list[dict]         # {"llamada", "motivo"} que no se pudieron aceptar
    conteo: dict                   # literales, anclados, pendientes_iniciales, rescatados, reemplazados, eliminados
    filas: list[dict]
    ids_filas: list[str]           # id de la entidad o relacion de cada fila
    grafo: dict
    errores: list[str]
    intentos: int
    historial: list[dict]


def _llamadas(msg):
    return [{**(c["function"].get("arguments") or {}), "funcion": c["function"]["name"]}
            for c in msg.get("tool_calls") or []]


def _pedido(st):
    return f"ADR `{st['archivo']}` from the repository {st['repo']}:\n\n{st['texto']}"


def _ficha(c):
    """Entidad o relacion tal como la ve Qwen."""
    return {"id": c.get("id"), "function": c["funcion"], **{k: v for k, v in c.items() if k not in ("id", "funcion")}}


def _fichas(xs):
    return json.dumps([_ficha(x) for x in xs], ensure_ascii=False, indent=1) if xs else "none"


def nodo_extraer_entidades(st: Estado) -> Estado:
    msg = chat([{"role": "system", "content": SISTEMA}, {"role": "user", "content": _pedido(st)}],
               herramientas=HERRAMIENTAS_ENTIDADES, registro=st["registro"],
               etiqueta=f"entidades|{st['repo']}|{st['archivo']}|1")
    return {"crudas": _llamadas(msg), "intentos": 1}


def anclar(texto: str, ev: str) -> tuple[str | None, float]:
    """Fragmento literal del ADR (espacios normalizados) mas parecido a `ev` y su similitud.

    Dos fases: (1) las 5 ventanas de len(ev) palabras con mas palabras en comun con
    `ev` (un recorrido lineal); (2) alrededor de cada una se prueban inicios y
    longitudes cercanos y se queda el de mayor SequenceMatcher.ratio() sin mayusculas.
    """
    plano = re.sub(r"\s+", " ", texto).strip()
    e = re.sub(r"\s+", " ", ev or "").strip()
    if not e:
        return None, 0.0
    if e.lower() in plano.lower():
        return e, 1.0
    pal = plano.split(" ")
    clave = [re.sub(r"\W+", "", w.lower()) for w in pal]
    objetivo = {re.sub(r"\W+", "", w.lower()) for w in e.split(" ")} - {""}
    n = len(e.split(" "))
    comunes = [sum(clave[j] in objetivo for j in range(i, min(i + n, len(pal)))) for i in range(len(pal))]
    semillas = sorted(range(len(pal)), key=lambda i: -comunes[i])[:5]
    sm = difflib.SequenceMatcher(autojunk=False)
    sm.set_seq2(e.lower())
    mejor, frag = 0.0, None
    holgura = min(5, max(2, n // 5))
    for s in semillas:
        for i in range(max(0, s - holgura), min(len(pal), s + holgura + 1)):
            for largo in range(max(1, n - holgura), n + holgura + 1):
                cand = " ".join(pal[i:i + largo])
                sm.set_seq1(cand.lower())
                if sm.real_quick_ratio() <= mejor or sm.quick_ratio() <= mejor:
                    continue
                r = sm.ratio()
                if r > mejor:
                    mejor, frag = r, cand
    return (frag, mejor) if mejor >= UMBRAL_ANCLA else (None, mejor)


def _palabras(s):
    return [w for w in re.sub(r"[^a-z0-9.]+", " ", (s or "").lower()).split() if len(w) > 2]


def _nombra(nombre, ev):
    """La evidencia nombra la opcion: aparece al menos la mitad de las palabras de su nombre."""
    pal, e = _palabras(nombre), " ".join(_palabras(ev))
    return not pal or sum(w in e for w in pal) / len(pal) >= 0.5


def _nombra_adr(archivo, ev):
    """La evidencia de una relacion nombra al otro ADR: aparece su numero (0011 = 11) o, si no tiene, su nombre."""
    if m := re.match(r"\d+", archivo):
        return int(m.group()) in {int(x) for x in re.findall(r"\d+", ev or "")}
    return _nombra(archivo.removesuffix(".md").replace("-", " "), ev)


DECLARA_ESTADO = re.compile(r"^\W*status\b", re.I | re.M)   # "Status: ...", "## Status", "status:" (front matter)


def _clave(c):
    return c["funcion"], re.sub(r"\s+", " ", c.get("evidence", "")).strip().lower()


def _nuevo_id(funcion, usados):
    p, k = PREFIJO[funcion], 1
    while f"{p}{k}" in usados:
        k += 1
    return f"{p}{k}"


class _Registro:
    """Entidades y relaciones aceptadas de un ADR, con las operaciones que aplican anclar y extraer_relaciones."""

    def __init__(self, st):
        self.st = st
        self.ents = [dict(e) for e in st.get("entidades", [])]
        self.rels = [dict(r) for r in st.get("relaciones", [])]
        self.conteo = dict(st.get("conteo") or dict.fromkeys(
            ["literales", "anclados", "rescatados", "reemplazados", "eliminados"], 0))
        self.reintento = st["intentos"] > 1
        self.pendientes, self.nuevas = [], []
        self.usados = set(st.get("ids_usados", [])) | {x["id"] for x in self.ents + self.rels if x.get("id")}   # un id eliminado no se reutiliza

    def _pend(self, c, motivo):
        self.pendientes.append({"llamada": c, "motivo": motivo})

    def _anclada(self, c):
        """Copia de c con la evidencia sustituida por el literal del ADR, o None (queda pendiente)."""
        frag, sim = anclar(self.st["texto"], c.get("evidence", ""))
        if frag is None:
            self._pend(c, f"the evidence does not appear verbatim in the ADR (similarity {sim:.2f})")
            return None, sim
        return {**c, "evidence": frag}, sim

    def _contar(self, sim):
        self.conteo["rescatados" if self.reintento else ("literales" if sim == 1.0 else "anclados")] += 1

    def eliminar(self, i):
        """Elimina la entidad o relacion i y, en cascada, las relaciones que la usan como extremo."""
        antes = len(self.ents) + len(self.rels)
        self.ents = [e for e in self.ents if e["id"] != i]
        self.rels = [r for r in self.rels if r.get("id") != i and i not in r.values()]
        if len(self.ents) + len(self.rels) < antes:
            self.conteo["eliminados"] += 1
            return True
        return False

    def entidad(self, c):
        f, objetivo = c["funcion"], c.pop("replaces", None)
        c, sim = self._anclada(c)
        if c is None:
            return
        if f == "alternative" and not _nombra(c.get("name", ""), c["evidence"]):
            self._pend(c, "the evidence does not name the option; quote the text that describes THAT option")
            return
        if any(_clave(e) == _clave(c) for e in self.ents if e["id"] != objetivo):
            return                                            # repetida
        mismas = _ids(self.ents, f)
        if objetivo not in mismas:
            objetivo = mismas[0] if self.reintento and f in UNICAS and len(mismas) == 1 else None
        if objetivo:                                          # corrige la registrada: conserva su id y sus relaciones
            self.ents = [{**c, "id": objetivo} if e["id"] == objetivo else e for e in self.ents]
            self.conteo["reemplazados"] += 1
            return
        i = _nuevo_id(f, self.usados)
        self.usados.add(i)
        self.ents.append({"id": i, **c})
        self.nuevas.append(i)
        self._contar(sim)

    def relacion(self, c):
        f = c["funcion"]
        if f == "adr_relation":
            objetivo = c.pop("replaces", None)
            if c.get("type") not in TIPOS_REL or c.get("direction") not in SENTIDO:
                return self._pend(c, f"type must be one of {TIPOS_REL} and direction one of {SENTIDO}")
            if c.get("other_adr") not in self.st["otros"]:
                return self._pend(c, "other_adr is not a file of this repository; choose it from the given list")
            c, sim = self._anclada(c)
            if c is None:
                return
            if not _nombra_adr(c["other_adr"], c["evidence"]):
                return self._pend(c, "the evidence does not name that ADR; a declared relation quotes the text that "
                                     "mentions it (e.g. 'Superseded by ADR-0011'). If the text does not mention it, do not call it")
            clave = (c["type"], c["direction"], c["other_adr"])
            if any((r["type"], r["direction"], r["other_adr"]) == clave for r in self.rels
                   if r["funcion"] == f and r["id"] != objetivo):
                return
            if objetivo in {r["id"] for r in self.rels if r["funcion"] == f}:
                self.rels = [{**c, "id": objetivo} if r.get("id") == objetivo else r for r in self.rels]
                self.conteo["reemplazados"] += 1
                return
            i = _nuevo_id(f, self.usados)
            self.usados.add(i)
            self.rels.append({"id": i, **c})
            self._contar(sim)
            return
        suj, fs, obj, fo = ENLACES[f]
        if c.get(suj) not in _ids(self.ents, fs):
            return self._pend(c, f"'{c.get(suj)}' is not the id of a recorded {fs}")
        if obj and c.get(obj) not in _ids(self.ents, fo):
            return self._pend(c, f"'{c.get(obj)}' is not the id of a recorded {fo}")
        if f == "normalized_status" and c.get("normalized") not in ESTADOS:
            return self._pend(c, f"normalized must be one of {ESTADOS}")
        c = {k: v for k, v in c.items() if k in ("funcion", suj, obj, "normalized")}
        previa = [r for r in self.rels if r["funcion"] == f and r[suj] == c[suj]]
        self.rels = [r for r in self.rels if not (r["funcion"] == f and r[suj] == c[suj])] + [c]   # una por sujeto
        if previa and previa[0] != c:
            self.conteo["reemplazados"] += 1

    def aplicar(self, crudas):
        """remove primero, luego entidades, luego relaciones (que pueden apuntar a lo recien corregido)."""
        for c in crudas:
            if c["funcion"] == "remove" and not self.eliminar(c.get("id", "")):
                self._pend(c, f"'{c.get('id')}' is not the id of a recorded element")
        for c in crudas:
            if c["funcion"] in FUNCIONES_ENTIDAD:
                self.entidad(dict(c))
        for c in crudas:
            if c["funcion"] in FUNCIONES_RELACION:
                self.relacion(dict(c))
        for c in crudas:
            if c["funcion"] not in FUNCIONES_ENTIDAD and c["funcion"] not in FUNCIONES_RELACION | {"remove"}:
                self._pend(c, f"unknown function {c['funcion']}")


def nodo_anclar(st: Estado) -> Estado:
    reg = _Registro(st)
    reg.aplicar(st["crudas"])
    if not reg.reintento:
        reg.conteo["pendientes_iniciales"] = len(reg.pendientes)
    return {"entidades": reg.ents, "relaciones": reg.rels, "nuevas": reg.nuevas, "ids_usados": sorted(reg.usados),
            "pendientes": reg.pendientes, "conteo": reg.conteo}


TAREA = {"chosen_alternative": "- chosen_alternative: if the decision adopts one of the recorded alternatives, link them (one call).",
         "argument_of": "- argument_of: for EACH argument, the alternative it is a pro or con of.",
         "normalized_status": "- normalized_status: for EACH status, its normalized value.",
         "adr_relation": "- adr_relation: ONLY if the text explicitly mentions another ADR of the list (by number, name or "
                         "link); quote that mention as evidence. If no other ADR is mentioned, do not call it."}


def nodo_extraer_relaciones(st: Estado) -> Estado:
    """KGGen, paso 2: relaciones entre las entidades ya ancladas. En un reintento, solo las de las entidades nuevas."""
    inicial = st["intentos"] == 1
    nuevas = set(st.get("nuevas", []))
    ya_elegida = any(r["funcion"] == "chosen_alternative" for r in st["relaciones"])
    sujetos = None if inicial else set(nuevas)
    if not inicial and nuevas & set(_ids(st["entidades"], "alternative")):
        sujetos |= set(_ids(st["entidades"], "decision"))   # una alternativa nueva puede ser la elegida
    herr = [h for h in herramientas_relaciones(st["entidades"], st["otros"], sujetos, con_adr=inicial)
            if not (h["function"]["name"] == "chosen_alternative" and ya_elegida)]
    if not herr:
        return {"crudas_relaciones": []}
    pedido = (f"{_pedido(st)}\n\n"
              "Entities already extracted from this ADR, each with its id (their evidence was verified against the text):\n"
              f"{_fichas(st['entidades'])}\n\n"
              + ("" if inicial else f"Relations already recorded: {_fichas(st['relaciones'])}\n"
                                    f"New entities to link: {sorted(nuevas)}.\n\n")
              + f"Other ADRs in the same repository: {st['otros'] or 'none'}.\n\n"
              "Record the relations by calling the functions. Subject and object must be ids from the entities list.\n"
              + "\n".join(TAREA[h["function"]["name"]] for h in herr))
    msg = chat([{"role": "system", "content": SISTEMA_RELACIONES}, {"role": "user", "content": pedido}],
               herramientas=herr, registro=st["registro"],
               etiqueta=f"relaciones|{st['repo']}|{st['archivo']}|{st['intentos']}")
    crudas = _llamadas(msg)
    reg = _Registro(st)
    for c in crudas:
        if c["funcion"] in FUNCIONES_RELACION:
            reg.relacion(dict(c))
        else:
            reg._pend(c, f"unknown function {c['funcion']}")
    conteo = reg.conteo
    if inicial:
        conteo["pendientes_iniciales"] = conteo.get("pendientes_iniciales", 0) + len(reg.pendientes)
    return {"crudas_relaciones": crudas, "relaciones": reg.rels, "pendientes": st["pendientes"] + reg.pendientes,
            "conteo": conteo, "ids_usados": sorted(reg.usados)}


def _menciona(funcion, st):
    return (any(p["llamada"]["funcion"] == funcion for p in st["pendientes"])
            or any(re.search(rf"\b{funcion}\b", e) for e in st.get("errores", [])))


def herramientas_corregir(st):
    ents, rels = st["entidades"], st["relaciones"]
    h = []
    for x in HERRAMIENTAS_ENTIDADES:
        f = x["function"]["name"]
        if not _menciona(f, st):
            continue                                      # solo se corrige lo pendiente o con error: el reintento no re-extrae
        h.append(_reemplaza(copy.deepcopy(x), _ids(ents, f)))
    h += herramientas_relaciones(ents + rels, st["otros"], reemplazo=True)
    ids = [x["id"] for x in ents + rels if x.get("id")]
    if ids:
        h.append(_r("remove", "Deletes a recorded entity or relation that is wrong or duplicated, together with the "
                    "relations that use it.", id=S("Id to delete.", ids)))
    return h


def nodo_corregir(st: Estado) -> Estado:
    pend = [{"function": p["llamada"]["funcion"],
             "arguments": {k: v for k, v in p["llamada"].items() if k != "funcion"}, "problem": p["motivo"]}
            for p in st["pendientes"]]
    pedido = (f"{_pedido(st)}\n\n"
              f"Recorded entities (do not repeat them):\n{_fichas(st['entidades'])}\n\n"
              f"Recorded relations:\n{_fichas(st['relaciones'])}")
    if pend:
        pedido += ("\n\nThese calls were NOT recorded because of the problem indicated:\n"
                   + json.dumps(pend, ensure_ascii=False, indent=1)
                   + "\n\nFor each one, call its function again with the evidence copied EXACTLY from the ADR: "
                   "a single continuous fragment, without '...', without joining separate sentences and without translating. "
                   "If the element is not in the ADR, do not call it.")
    if st.get("errores"):
        pedido += "\n\nThe validator also found these errors:\n- " + "\n- ".join(st["errores"])
    pedido += ("\n\nTo correct a recorded element, call its function with `replaces` set to its id. "
               "To delete one, call remove. Do not add a second copy of an element that is already recorded.")
    herr = herramientas_corregir(st)
    msg = chat([{"role": "system", "content": SISTEMA}, {"role": "user", "content": pedido}],
               herramientas=herr, registro=st["registro"],
               etiqueta=f"corregir|{st['repo']}|{st['archivo']}|{st['intentos'] + 1}")
    ofrecidas = {h["function"]["name"] for h in herr}
    # una llamada a una funcion no ofrecida (p. ej. decision cuando la registrada esta bien) se ignora
    return {"crudas": [c for c in _llamadas(msg) if c["funcion"] in ofrecidas], "intentos": st["intentos"] + 1}


def _fila(st, elemento, ev, **kw):
    f = dict.fromkeys(COLUMNAS, "")
    f.update(repo=st["repo"], archivo=st["archivo"], elemento=elemento, evidencia=(ev or "").strip(), **kw)
    return f


def a_filas(st: Estado) -> tuple[list[dict], list[str]]:
    """Filas de la hoja (mismo formato que el gold) y, en paralelo, el id de cada una."""
    por_id = {e["id"]: e for e in st["entidades"]}
    rels = st["relaciones"]
    elegidas = {r["alternative"] for r in rels if r["funcion"] == "chosen_alternative"}
    alt_de = {r["argument"]: r["alternative"] for r in rels if r["funcion"] == "argument_of"}
    norm = {r["status"]: r["normalized"] for r in rels if r["funcion"] == "normalized_status"}
    pol = lambda c: POLARIDAD.get(c.get("polarity", ""), c.get("polarity", ""))  # noqa: E731
    filas, ids = [], []
    for c in st["entidades"]:
        n, ev, i = c["funcion"], c.get("evidence", ""), c["id"]
        if n == "alternative":
            filas.append(_fila(st, "alternativa", ev, valor=c.get("name", ""), elegida="1" if i in elegidas else "0"))
        elif n == "argument":
            alt = por_id.get(alt_de.get(i, ""), {})
            filas.append(_fila(st, "argumento", ev, polaridad=pol(c), alternativa=alt.get("name") or alt.get("evidence", "")))
        elif n == "consequence":
            filas.append(_fila(st, "consecuencia", ev, polaridad=pol(c)))
        elif n == "participant":
            filas.append(_fila(st, "participante", ev, valor=c.get("name", ""), rol=c.get("role", "")))
        elif n == "decision":
            filas.append(_fila(st, "decision", ev, valor=c.get("summary", "")))
        elif n == "status":
            filas.append(_fila(st, "estado", ev, valor=c.get("literal", ""), estado_normalizado=norm.get(i, "")))
        else:
            filas.append(_fila(st, ELEMENTO[n], ev))
        ids.append(i)
    for r in rels:
        if r["funcion"] == "adr_relation":
            este, otro = st["archivo"], r.get("other_adr", "")
            nuevo, afect = (este, otro) if r.get("direction") == "this_is_source" else (otro, este)
            filas.append(_fila(st, "relacion", r.get("evidence", ""), tipo_relacion=r.get("type", ""),
                               adr_nuevo=nuevo, adr_afectado=afect))
            ids.append(r["id"])
    return filas, ids


def _nodos_de_filas(st, filas, ids):
    """Nodo del grafo -> id, siguiendo los nombres que pone csv_a_grafo.construir()."""
    a, k, out = nodo_adr(st["repo"], st["archivo"]), {}, {}
    corto = {"alternativa": "alt", "argumento": "arg", "consecuencia": "cons", "participante": "part"}
    for f, i in zip(filas, ids):
        el = f["elemento"]
        k[el] = k.get(el, 0) + 1
        if el in SIMPLES:
            out[f"{a}_{el}{k[el]}"] = i
        elif el in corto:
            out[f"{a}_{corto[el]}{k[el]}"] = i
        elif el == "estado":
            out.setdefault(f"{a}_status", i)
        elif el == "relacion":
            an, aa = nodo_adr(st["repo"], f["adr_nuevo"]), nodo_adr(st["repo"], f["adr_afectado"])
            out.setdefault(f"rd_{an.split('__', 1)[1]}__{aa.split('__', 1)[1]}__por_{a.split('__', 1)[1]}", i)
    return out


UNICA = {"hasDecisionStatement": ("decision", "decision was recorded {n} times ({ids}); an ADR has exactly one decision: "
                                              "remove the extra ones"),
         "hasStatusStatement": ("status", "status was recorded {n} times ({ids}); an ADR declares exactly one status: "
                                          "remove the extra ones"),
         "hasNormalizedStatus": ("status", "status was recorded {n} times ({ids}); an ADR declares exactly one status: "
                                           "remove the extra ones"),
         "selectsAlternative": ("decision", "{n} alternatives are marked as chosen; chosen_alternative must link the "
                                            "decision to only one")}
CAMPO = {"estado_normalizado": "normalized", "polaridad": "polarity", "rol": "role", "tipo_relacion": "type"}


def _para_qwen(origen: str, msg: str, ref: str = "", ents=()) -> str:
    """Error del validador (en espanol, con nombres de columnas o del esquema) en terminos de las funciones de Qwen
    y del id al que se refiere."""
    fn = FUNCION.get(origen, origen)
    quien = f"{fn} {ref}".strip()
    if m := re.search(r"'(\w+)' es Functional y tiene (\d+) valores", msg):
        f, texto = UNICA.get(m.group(1), (fn, m.group(1) + " must have one value and has {n}"))
        return texto.format(n=m.group(2), ids=", ".join(_ids(ents, f)))
    if re.search(r"estado_normalizado '' no valid|StatusStatement sin hasNormalizedStatus", msg):
        return f"{f'status {ref}'.strip()}: it has no normalized value; call normalized_status for it"
    if m := re.search(r"(estado_normalizado|polaridad|rol|tipo_relacion) '(.*)' no valid", msg):
        return f"{quien}: {CAMPO[m.group(1)]} '{m.group(2)}' is not one of the allowed values"
    for patron, texto in (
            (r"la columna alternativa no coincide", "it is not linked to any recorded alternative; call argument_of for it"),
            (r"fila sin evidencia", "empty evidence"),
            (r"no aparece en el ADR de origen", "the evidence does not appear verbatim in the ADR"),
            (r"faltan adr_nuevo o adr_afectado", "other_adr is missing"),
            (r"no existe en el corpus", "other_adr is not a file of this repository"),
            (r"origen y destino son el mismo ADR", "an ADR cannot be related to itself"),
            (r"deberia ser uno de sus extremos", "this ADR must be one of the two ends of the relation")):
        if re.search(patron, msg):
            return f"{quien}: {texto}"
    if re.search(r"falta hasDecisionStatement", msg):
        return "missing decision: call the decision function exactly once"
    return f"validator error in {quien}: {msg}"


def nodo_escribir(st: Estado) -> Estado:
    filas, ids = a_filas(st)
    G, problemas, _ = construir(filas)
    errores = [_para_qwen(filas[i]["elemento"], p, ids[i], st["entidades"]) for i, p in problemas]
    return {"filas": filas, "ids_filas": ids, "grafo": nx.node_link_data(G, edges="links"), "errores": errores}


def nodo_validar(st: Estado) -> Estado:
    G = nx.node_link_graph(st["grafo"], directed=True, multigraph=True, edges="links")
    hallazgos, met = comprobar(G, CORPUS / "adr")
    propio = nodo_adr(st["repo"], st["archivo"])
    de_nodo = _nodos_de_filas(st, st["filas"], st["ids_filas"])
    elemento_de = {i: f["elemento"] for f, i in zip(st["filas"], st["ids_filas"])}
    errores = list(st.get("errores", []))
    for h in hallazgos:
        if h.severidad == "error" and (h.nodo.startswith(propio) or h.nodo.startswith("rd_")):
            ref = de_nodo.get(h.nodo, "")
            errores.append(_para_qwen(elemento_de.get(ref, h.tipo), h.mensaje, ref, st["entidades"]))
    if not any(f["elemento"] == "decision" for f in st["filas"]):
        errores.append("missing decision: call the decision function exactly once")
    if DECLARA_ESTADO.search(st["texto"]) and not any(f["elemento"] == "estado" for f in st["filas"]):
        errores.append("missing status: the ADR declares a status (Status line or section); call status with it as evidence")
    errores = list(dict.fromkeys(errores))           # dos hallazgos del mismo problema dan el mismo mensaje
    hist = st.get("historial", []) + [{"intento": st["intentos"], "errores": errores,
                                       "crudas": st["crudas"],          # tal como las escribio Qwen, antes de anclar
                                       "crudas_relaciones": st.get("crudas_relaciones", []),
                                       "pendientes": st["pendientes"],
                                       "n_elementos": len(st["filas"]),
                                       "entidades": st["entidades"], "relaciones": st["relaciones"],
                                       "fundamentadas": f"{met['grounded_ok']}/{met['grounded_total']}"}]
    return {"errores": errores, "historial": hist}


def _siguiente(st: Estado) -> str:
    return "corregir" if (st["pendientes"] or st["errores"]) and st["intentos"] < MAX_INTENTOS else END


def construir_pipeline(checkpointer=None):
    g = StateGraph(Estado)
    g.add_node("extraer_entidades", nodo_extraer_entidades)
    g.add_node("anclar", nodo_anclar)
    g.add_node("extraer_relaciones", nodo_extraer_relaciones)
    g.add_node("escribir", nodo_escribir)
    g.add_node("validar", nodo_validar)
    g.add_node("corregir", nodo_corregir)
    g.set_entry_point("extraer_entidades")
    g.add_edge("extraer_entidades", "anclar")
    g.add_edge("anclar", "extraer_relaciones")
    g.add_edge("extraer_relaciones", "escribir")
    g.add_edge("escribir", "validar")
    g.add_conditional_edges("validar", _siguiente, {"corregir": "corregir", END: END})
    g.add_edge("corregir", "anclar")
    return g.compile(checkpointer=checkpointer)


def checkpointer(particion_sufijo: str) -> SqliteSaver:
    """Guardado del estado tras cada nodo en datos/checkpoints/<particion><sufijo>.sqlite."""
    (DATOS / "checkpoints").mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATOS / "checkpoints" / f"{particion_sufijo}.sqlite", check_same_thread=False)
    return SqliteSaver(conn)


def config_adr(repo: str, archivo: str) -> dict:
    """Un hilo de LangGraph por ADR: su historial de checkpoints no se mezcla con el de otros."""
    return {"configurable": {"thread_id": f"{repo}|{archivo}"}, "recursion_limit": 40}


def correr_adr(app, r: dict, registro: str, rehacer: bool = False) -> tuple[dict, bool]:
    """Ejecuta el pipeline sobre un ADR. Devuelve (estado final, reanudado).

    Si el hilo del ADR tiene un checkpoint a medias (quedan nodos por ejecutar), retoma
    desde ahi; si no, empieza con el estado inicial. Con rehacer se borra el hilo antes.
    """
    cfg = config_adr(r["repo"], r["filename"])
    if rehacer:
        app.checkpointer.delete_thread(cfg["configurable"]["thread_id"])
    previo = app.get_state(cfg)
    if previo.next:                                  # se corto en mitad del grafo
        return app.invoke(None, cfg), True
    if previo.values.get("historial"):               # termino, pero no llego a escribirse el grafo
        return previo.values, True
    otros = sorted(x["filename"] for x in manifiesto() if x["repo"] == r["repo"] and x["filename"] != r["filename"])
    inicial = {"repo": r["repo"], "archivo": r["filename"], "texto": texto_adr(r["repo"], r["filename"]),
               "otros": otros, "registro": registro, "intentos": 0, "errores": [], "entidades": [], "relaciones": []}
    return app.invoke(inicial, cfg), False


def inspeccionar(app, repo: str, archivo: str) -> None:
    """Estado que dejo cada nodo en el ultimo checkpoint del ADR, en orden de ejecucion."""
    pasos = list(app.get_state_history(config_adr(repo, archivo)))[::-1]
    if not pasos:
        print("sin checkpoints para", f"{repo}|{archivo}")
        return
    for antes, despues in zip(pasos, pasos[1:]):
        nodo, v = antes.next[0], despues.values
        if nodo == "__start__":                      # checkpoint del estado inicial, sin nodo que lo produzca
            continue
        print(f"paso {despues.metadata.get('step'):>2}  {nodo:<18} intento={v.get('intentos', 0)}  "
              f"crudas={len(v.get('crudas', []))}  entidades={len(v.get('entidades', []))}  "
              f"relaciones={len(v.get('relaciones', []))}  pendientes={len(v.get('pendientes', []))}  "
              f"filas={len(v.get('filas', []))}  errores={len(v.get('errores', []))}")
        for e in v.get("errores", []) if nodo in ("escribir", "validar") else []:
            print(f"           - {e}")
    print("siguiente:", pasos[-1].next or "fin")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", choices=["desarrollo", "prueba"], default="desarrollo")
    ap.add_argument("--limite", type=int)
    ap.add_argument("--adr", help="repo|archivo.md para correr uno solo")
    ap.add_argument("--rehacer", action="store_true", help="volver a correr los ADR que ya tienen grafo")
    ap.add_argument("--sufijo", default="", help="sufijo extra de las salidas (grafos, corridas, registro, checkpoints)")
    ap.add_argument("--inspeccionar", metavar="REPO|ARCHIVO", help="mostrar el estado tras cada nodo de ese ADR y salir")
    args = ap.parse_args()
    sufijo = f"_{args.sufijo}" if args.sufijo else ""

    app = construir_pipeline(checkpointer(f"{args.particion}{sufijo}"))
    if args.inspeccionar:
        inspeccionar(app, *args.inspeccionar.split("|", 1))
        return

    part = particion()
    objetivos = [r for r in manifiesto() if part[f"{r['repo']}|{r['filename']}"] == args.particion]
    if args.adr:
        objetivos = [r for r in manifiesto() if f"{r['repo']}|{r['filename']}" == args.adr]
    objetivos = objetivos[:args.limite] if args.limite else objetivos

    sal = DATOS / "grafos" / f"{args.particion}{sufijo}"
    sal.mkdir(parents=True, exist_ok=True)
    (DATOS / "corridas").mkdir(exist_ok=True)
    for r in objetivos:
        nombre = nodo_adr(r["repo"], r["filename"])
        if (sal / f"{nombre}.json").exists() and not args.rehacer:
            print(f"--  {r['filename']:<55} ya corrido")
            continue
        t0 = time.perf_counter()
        fin, reanudado = correr_adr(app, r, f"pipeline{sufijo}", args.rehacer)
        seg = time.perf_counter() - t0
        (sal / f"{nombre}.json").write_text(json.dumps({"filas": fin["filas"], "grafo": fin["grafo"],
                                                         "historial": fin["historial"]}, ensure_ascii=False, indent=1),
                                           encoding="utf-8")
        # segundos: solo los de esta ejecucion; si se reanudo, el costo completo esta en registros/pipeline.jsonl
        res = {"adr": f"{r['repo']}|{r['filename']}", "intentos": fin["intentos"], "segundos": round(seg, 1),
               "reanudado": reanudado, "errores_finales": fin["errores"], "elementos": len(fin["filas"]),
               **fin["conteo"], "descartados": len(fin["pendientes"])}
        with open(DATOS / "corridas" / f"{args.particion}{sufijo}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(res, ensure_ascii=False) + "\n")
        print(f"{'OK ' if not fin['errores'] else 'ERR'} {r['filename']:<55} intentos={fin['intentos']} "
              f"{len(fin['filas'])} elementos {seg:.0f}s" + (" (reanudado)" if reanudado else "")
              + (f"  {fin['errores'][:2]}" if fin["errores"] else ""))


if __name__ == "__main__":
    main()
