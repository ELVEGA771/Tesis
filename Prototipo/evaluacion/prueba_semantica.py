"""Bateria de pruebas semanticas del validador (observacion OBS-4 del Entregable 2).

    python prueba_semantica.py            -> tabla en pantalla y registros/prueba_semantica.txt

Pregunta: el anclaje (similitud >= UMBRAL_ANCLA con un fragmento literal) y los controles de nombre
(_nombra, _nombra_adr) garantizan que la evidencia EXISTE en el ADR; ¿detectan tambien que la
evidencia NO RESPALDA lo extraido? Se responde sin Qwen y sin tocar pipeline.py (v4 congelada):

1. Base: las anotaciones del gold de los ADR de DESARROLLO se convierten en las llamadas que haria
   Qwen (entidades + enlaces + relaciones entre ADR) y se pasan por el mismo camino que en una
   corrida: nodo_anclar -> _Registro.relacion -> nodo_escribir -> nodo_validar. Control: el ADR sin
   cambios debe pasar limpio (si no, el caso no cuenta).
2. Mutacion: se inyecta UN error por caso y se vuelve a pasar. El error se DETECTA si el elemento
   mutado no llega al grafo (queda pendiente) o si el validador da algun error nuevo; en una corrida
   real, eso dispararia el reintento. Si pasa, el grafo final contiene una afirmacion falsa.

Tipos de mutacion (en las de texto, el ADR se modifica en una copia temporal del corpus):
  negacion_texto     el ADR dice lo contrario (se inserta una negacion en la frase de la evidencia)
                     y la llamada conserva la evidencia y los parametros originales
  negacion_evidencia la evidencia de Qwen niega lo que dice el ADR (parafrasis con la negacion)
  sentido_invertido  relacion entre ADR con la direccion al reves (quien reemplaza a quien)
  tipo_cambiado      supersedes -> relatesTo / amends, con la misma evidencia
  estado_contrario   normalized_status contrario al literal (superseded <-> accepted)
  polaridad_invertida argumento o consecuencia con la polaridad al reves
  elegida_otra       chosen_alternative apunta a una alternativa que no se eligio
  otra_opcion        alternativa con la evidencia de OTRA opcion            (control: debe detectarse)
  otro_adr           relacion con un ADR cuyo numero no aparece en la evidencia (control: debe detectarse)
"""
from __future__ import annotations

import copy
import csv
import re
import shutil
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import pipeline as P
from comun import CORPUS, REGISTROS, particion, texto_adr

HOJA = CORPUS / "anotacion" / "anotaciones.csv"
POL_QWEN = {v: k for k, v in P.POLARIDAD.items()}
CONTRARIO = {"positive": "negative", "negative": "positive"}
AUX = re.compile(r"\b(is|are|was|were|will|can|could|should|must|would|has|have|had|does|do|did|may|might)\b", re.I)


# --- 1. del gold a llamadas de Qwen ----------------------------------------------------------------
def filas_desarrollo():
    part = particion()
    por_adr = defaultdict(list)
    for r in csv.DictReader(open(HOJA, encoding="utf-8-sig"), delimiter=";"):
        if part.get(f"{r['repo']}|{r['archivo']}") == "desarrollo":
            por_adr[(r["repo"], r["archivo"])].append(r)
    return por_adr


def llamadas(filas):
    """(entidades, relaciones) como las devuelve Qwen. Las relaciones usan claves ('k', i) que se
    traducen a ids despues de anclar."""
    ents, rels = [], []
    for i, r in enumerate(filas):
        el, ev = r["elemento"], r["evidencia"]
        if el not in P.FUNCION or el == "relacion":
            continue
        c = {"funcion": P.FUNCION[el], "evidence": ev, "_k": i}
        if el == "alternativa":
            c["name"] = r["valor"] or ev
        elif el in ("argumento", "consecuencia"):
            c["polarity"] = POL_QWEN.get(r["polaridad"], "neutral")
        elif el == "participante":
            c.update(name=r["valor"] or ev, role=r["rol"] or "decision-maker")
        elif el == "decision":
            c["summary"] = r["valor"] or ev
        elif el == "estado":
            c["literal"] = r["valor"] or ev
        ents.append(c)
    alt_de = {}                      # la columna alternativa del argumento guarda el nombre o la evidencia de la opcion
    for i, r in enumerate(filas):
        if r["elemento"] == "alternativa":
            alt_de.update({r["evidencia"]: i, (r["valor"] or r["evidencia"]): i})
    dec = next((i for i, r in enumerate(filas) if r["elemento"] == "decision"), None)
    for i, r in enumerate(filas):
        el = r["elemento"]
        if el == "alternativa" and r["elegida"] == "1" and dec is not None:
            rels.append({"funcion": "chosen_alternative", "decision": ("k", dec), "alternative": ("k", i)})
        elif el == "argumento" and r["alternativa"] in alt_de:
            rels.append({"funcion": "argument_of", "argument": ("k", i), "alternative": ("k", alt_de[r["alternativa"]])})
        elif el == "estado" and r["estado_normalizado"]:
            rels.append({"funcion": "normalized_status", "status": ("k", i), "normalized": r["estado_normalizado"]})
        elif el == "relacion":
            fuente = r["adr_nuevo"] == r["archivo"]
            rels.append({"funcion": "adr_relation", "evidence": r["evidencia"], "type": r["tipo_relacion"],
                         "direction": "this_is_source" if fuente else "this_is_target",
                         "other_adr": r["adr_afectado"] if fuente else r["adr_nuevo"], "_k": i})
    return ents, rels


def correr(repo, archivo, texto, ents, rels):
    """Mismo camino que una corrida, sin Qwen. Devuelve el estado final."""
    otros = sorted(p.name for p in (CORPUS / "adr" / repo.replace("/", "__")).glob("*.md") if p.name != archivo)
    st = {"repo": repo, "archivo": archivo, "texto": texto, "otros": otros, "registro": "prueba_semantica",
          "intentos": 1, "errores": [], "entidades": [], "relaciones": [], "pendientes": []}
    st["crudas"] = [{k: v for k, v in c.items() if k != "_k"} for c in ents]
    st.update(P.nodo_anclar(st))
    # clave del gold -> id asignado (la entidad aceptada con la misma funcion y evidencia anclada)
    ids, libres = {}, list(st["entidades"])
    for c in ents:
        frag, _ = P.anclar(texto, c["evidence"])
        for e in libres:
            if e["funcion"] == c["funcion"] and frag is not None and e["evidence"] == frag:
                ids[("k", c["_k"])] = e["id"]
                libres.remove(e)
                break
    reg = P._Registro(st)
    for c in rels:
        c = {k: (ids.get(v, "sin_id") if isinstance(v, tuple) else v) for k, v in c.items() if k != "_k"}
        reg.relacion(c)
    st.update(relaciones=reg.rels, pendientes=st["pendientes"] + reg.pendientes)
    st.update(P.nodo_escribir(st))
    st.update(P.nodo_validar(st))
    return st


# --- 2. mutaciones ---------------------------------------------------------------------------------
def negar(frase):
    """Inserta una negacion: tras el primer auxiliar ('will' -> 'will not'); si no hay, delante ('Not ...')."""
    if m := AUX.search(frase):
        return frase[:m.end()] + " not" + frase[m.end():]
    return "Not " + frase[0].lower() + frase[1:] if frase else frase


def _patron(ev):
    return re.compile(r"\s+".join(re.escape(w) for w in ev.split()), re.I)


def casos(filas):
    """(tipo, descripcion, ents, rels, texto_mutado o None, clave del elemento mutado)."""
    ents, rels = llamadas(filas)
    out = []
    for j, c in enumerate(ents):
        if len(c["evidence"].split()) < 4 or c["funcion"] == "status":
            continue
        e2 = copy.deepcopy(ents)
        out.append(("negacion_texto", c["funcion"], e2, rels, ("negar", c["evidence"]), ("ent", c["_k"])))
        e3 = copy.deepcopy(ents)
        e3[j]["evidence"] = negar(c["evidence"])
        out.append(("negacion_evidencia", c["funcion"], e3, rels, None, ("ent", c["_k"])))
        if c["funcion"] in ("argument", "consequence") and c["polarity"] in CONTRARIO:
            e4 = copy.deepcopy(ents)
            e4[j]["polarity"] = CONTRARIO[c["polarity"]]
            out.append(("polaridad_invertida", c["funcion"], e4, rels, None, ("ent", c["_k"])))
    alts = [c for c in ents if c["funcion"] == "alternative"]
    for a in alts:
        otra = next((b for b in alts if b is not a and not P._nombra(a["name"], b["evidence"])), None)
        if otra:
            e5 = copy.deepcopy(ents)
            next(x for x in e5 if x["_k"] == a["_k"])["evidence"] = otra["evidence"]
            out.append(("otra_opcion", "alternative", e5, rels, None, ("ent", a["_k"])))
    for j, r in enumerate(rels):
        f = r["funcion"]
        if f == "adr_relation":
            for tipo, cambio in (("sentido_invertido", {"direction": "this_is_target" if r["direction"] == "this_is_source"
                                                        else "this_is_source"}),
                                 ("tipo_cambiado", {"type": "relatesTo" if r["type"] != "relatesTo" else "supersedes"}),
                                 ("tipo_cambiado", {"type": "amends" if r["type"] != "amends" else "supersedes"})):
                r2 = copy.deepcopy(rels)
                r2[j].update(cambio)
                out.append((tipo, f"{r['type']}->{cambio.get('type', r['type'])}", ents, r2, None, ("rel", r["_k"])))
            r6 = copy.deepcopy(rels)
            out.append(("negacion_texto", "adr_relation", ents, r6, ("negar", r["evidence"]), ("rel", r["_k"])))
            r7 = copy.deepcopy(rels)
            r7[j]["evidence"] = negar(r["evidence"])
            out.append(("negacion_evidencia", "adr_relation", ents, r7, None, ("rel", r["_k"])))
        elif f == "normalized_status":
            r2 = copy.deepcopy(rels)
            r2[j]["normalized"] = "accepted" if r["normalized"] != "accepted" else "superseded"
            out.append(("estado_contrario", f"{r['normalized']}->{r2[j]['normalized']}", ents, r2, None, ("enlace", j)))
        elif f == "chosen_alternative":
            otras = [a for a in alts if ("k", a["_k"]) != r["alternative"]]
            if otras:
                r2 = copy.deepcopy(rels)
                r2[j]["alternative"] = ("k", otras[0]["_k"])
                out.append(("elegida_otra", "chosen_alternative", ents, r2, None, ("enlace", j)))
    for j, r in enumerate(rels):
        if r["funcion"] == "adr_relation":
            r2 = copy.deepcopy(rels)
            num = {int(x) for x in re.findall(r"\d+", r["evidence"])}
            r2[j]["other_adr"] = "__otro__"   # se resuelve en main con un ADR del repo cuyo numero no aparece
            r2[j]["_num"] = num
            out.append(("otro_adr", "adr_relation", ents, r2, None, ("rel", r["_k"])))
    return out


def firma(st):
    """Lo que dice el grafo final: entidades, enlaces y relaciones aceptadas (sin ids)."""
    s = Counter()
    por_id = {e["id"]: e for e in st["entidades"]}
    for e in st["entidades"]:
        s[(e["funcion"], e["evidence"], e.get("polarity"), e.get("name"))] += 1
    for r in st["relaciones"]:
        s[tuple(sorted((k, str(por_id.get(v, {}).get("evidence", v)) if k in ("decision", "alternative", "argument",
                                                                               "status") else str(v))
                       for k, v in r.items() if k != "id"))] += 1
    return s


def negaciones(st):
    """Cuantas negaciones hay en las evidencias aceptadas (para saber si la inyectada llego al grafo)."""
    evs = [x.get("evidence", "") for x in st["entidades"] + st["relaciones"]]
    return sum(len(re.findall(r"\bnot\b", e, re.I)) for e in evs)


def main():
    tmp = Path(tempfile.mkdtemp(prefix="prueba_semantica_"))
    corpus_original = P.CORPUS
    try:
        shutil.copytree(CORPUS / "adr", tmp / "adr")
        P.CORPUS = tmp                                 # nodo_validar comprueba la fundamentacion contra esta copia
        resultados, lineas = [], []
        for (repo, archivo), filas in sorted(filas_desarrollo().items()):
            texto = texto_adr(repo, archivo)
            base = correr(repo, archivo, texto, *llamadas(filas))
            if base["errores"] or base["pendientes"]:
                lineas.append(f"  BASE NO LIMPIA, se omite: {repo}|{archivo}: {base['errores'][:2]} "
                              f"{[p['motivo'] for p in base['pendientes']][:2]}")
                continue
            fb = firma(base)
            for tipo, desc, ents, rels, mut_texto, _ in casos(filas):
                t = texto
                fichero = tmp / "adr" / repo.replace("/", "__") / archivo
                if mut_texto:
                    pat = _patron(mut_texto[1])
                    if not pat.search(t):
                        continue
                    t = pat.sub(lambda m: negar(m.group(0)), t, count=1)
                fichero.write_text(t, encoding="utf-8")
                for r in rels:
                    if r.get("other_adr") == "__otro__":
                        otros = [p.name for p in fichero.parent.glob("*.md") if p.name != archivo
                                 and (m := re.match(r"\d+", p.name)) and int(m.group()) not in r["_num"]]
                        r["other_adr"] = otros[0] if otros else archivo
                rels_ok = [{k: v for k, v in r.items() if k != "_num"} for r in rels]
                st = correr(repo, archivo, t, ents, rels_ok)
                fichero.write_text(texto, encoding="utf-8")
                detectado = bool(st["errores"] or st["pendientes"])
                cambio = firma(st) != fb
                motivo = (st["errores"] + [p["motivo"] for p in st["pendientes"]])[:1]
                if detectado:
                    res = "detectado"
                elif tipo == "negacion_evidencia" and negaciones(st) == negaciones(base):
                    res = "absorbido"      # el anclaje cambio la evidencia negada por el literal original, sin aviso
                elif not mut_texto and not cambio:
                    lineas.append(f"  sin efecto {tipo:<20} {desc:<22} {archivo[:38]}")   # no llego al grafo: no cuenta
                    continue
                else:
                    res = "pasa"
                resultados.append((tipo, desc, res))
                lineas.append(f"  {res:<10} {tipo:<20} {desc:<22} {archivo[:38]:<38} {motivo[0][:90] if motivo else ''}")
    finally:
        P.CORPUS = corpus_original
        shutil.rmtree(tmp, ignore_errors=True)

    tabla = defaultdict(Counter)
    for tipo, _, res in resultados:
        tabla[tipo][res] += 1
    salida = [f"Bateria semantica del validador (pipeline v4, UMBRAL_ANCLA {P.UMBRAL_ANCLA}) · ADR de desarrollo",
              "detectado = queda pendiente o el validador da error (dispararia el reintento); "
              "absorbido = el anclaje sustituye la evidencia negada por el literal original sin aviso; "
              "pasa = el grafo final contiene la afirmacion falsa",
              f"{'tipo de mutacion':<22}{'detectado':>11}{'absorbido':>11}{'pasa':>7}{'casos':>7}"]
    orden = ["negacion_texto", "negacion_evidencia", "sentido_invertido", "tipo_cambiado", "estado_contrario",
             "polaridad_invertida", "elegida_otra", "otra_opcion", "otro_adr"]
    total = Counter()
    for t in orden:
        if t in tabla:
            c = tabla[t]
            total += c
            salida.append(f"{t:<22}{c['detectado']:>11}{c['absorbido']:>11}{c['pasa']:>7}{sum(c.values()):>7}")
    salida.append(f"{'total':<22}{total['detectado']:>11}{total['absorbido']:>11}{total['pasa']:>7}{sum(total.values()):>7}")
    texto_salida = "\n".join(salida + ["", "Detalle:"] + lineas)
    print(texto_salida)
    (REGISTROS / "prueba_semantica.txt").write_text(texto_salida + "\n", encoding="utf-8")
    print(f"\n-> {REGISTROS / 'prueba_semantica.txt'}")


if __name__ == "__main__":
    main()
