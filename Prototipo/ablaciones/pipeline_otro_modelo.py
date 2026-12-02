"""Ablacion de modelo: el MISMO pipeline (v1.3: mismas funciones, mismo codebook, mismo validador) con otro modelo.
Solo los ADR anotados de la particion. No toca pipeline.py ni comun.py (congelados para Qwen): cambia MODELO en memoria.

Dos adaptadores de INTERFAZ para gemma4 en Ollama (no cambian la tarea ni lo que se le pide al modelo):
  1) Multiturno: gemma4 devuelve UNA llamada a funcion por respuesta (Qwen las devuelve todas juntas). Se responde
     «recorded» como resultado de la herramienta y se pide la siguiente, hasta que no llame o solo repita.
  2) Relacion entre ADR (corregido el 2026-11-29, decidido solo con desarrollo):
     a) con el parametro llamado `type`, gemma4 nunca lo rellena (82 de 82 llamadas en prueba sin `type`, aunque
        `direction` y `other_adr` llegaban bien);
     b) renombrado a `relation_type` lo rellena, pero marca siempre direction=this_is_source, tambien ante
        «superseded by» (desarrollo: 2 de 5 relaciones bien, las 3 de los ADR reemplazados invertidas).
     Por eso a gemma4 se le presenta `adr_relation` con un solo parametro `relation` en la voz del texto del ADR
     (supersedes / superseded_by / amends / amended_by / relates_to), y su respuesta se traduce a type + direction
     antes de que el pipeline la vea. Lleva la misma informacion; Qwen sigue con su interfaz (type + direction), que
     tambien se ajusto en desarrollo (v1.3). En la prueba aislada del 22-11 esta interfaz dio a gemma4 5 de 5.

Uso (desde Prototipo/): python -u ejecutar.py pipeline_otro_modelo <modelo> <sufijo> [particion] [filtro_adr]
     python ejecutar.py pipeline_otro_modelo --probar-adaptador     (comprueba la traduccion sin llamar al modelo)"""
import copy
import json
import os
import sys

PROTO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # Prototipo/ (este script esta en ablaciones/)
sys.path[:0] = [PROTO] + [os.path.join(PROTO, c) for c in ("construccion", "recuperacion", "evaluacion")]
os.chdir(PROTO)

SEGUIR = ("recorded. Make the next call for the next entry; when every element of the ADR is recorded, "
          "reply DONE without calling any function.")
# voz del texto -> (type, direction) del pipeline
VOZ = {"supersedes": ("supersedes", "this_is_source"), "superseded_by": ("supersedes", "this_is_target"),
       "amends": ("amends", "this_is_source"), "amended_by": ("amends", "this_is_target"),
       "relates_to": ("relatesTo", "this_is_source")}
PARAM_VOZ = {"type": "string", "enum": list(VOZ),
             "description": "The relation as the text of THIS ADR states it: 'supersedes' (this ADR supersedes/replaces "
                            "the other one), 'superseded_by' (the other one supersedes/replaces this ADR), 'amends' (this "
                            "ADR amends the other one), 'amended_by' (the other one amends this ADR), 'relates_to' (any "
                            "other declared relation)."}


def herramientas_para_modelo(herramientas):
    """Copia de las funciones para el modelo: en adr_relation, type + direction -> relation (el pipeline no cambia)."""
    out = copy.deepcopy(herramientas)
    for h in out:
        if h["function"]["name"] != "adr_relation":
            continue
        par = h["function"]["parameters"]
        props = {}
        for k, v in par["properties"].items():
            if k == "type":
                props["relation"] = PARAM_VOZ
            elif k != "direction":
                props[k] = v
        par["properties"] = props
        req = [x for x in par.get("required", []) if x != "direction"]
        par["required"] = ["relation" if x == "type" else x for x in req]
    return out


def llamada_para_pipeline(llamada):
    """Traduce una llamada del modelo a los argumentos que espera el pipeline (relation -> type + direction)."""
    c = copy.deepcopy(llamada)
    args = c["function"].get("arguments") or {}
    if c["function"]["name"] == "adr_relation" and args.get("relation") in VOZ:
        args["type"], args["direction"] = VOZ[args.pop("relation")]
    c["function"]["arguments"] = args            # una voz invalida se deja tal cual: el validador la rechaza
    return c


def _probar():
    h = [{"type": "function", "function": {"name": "adr_relation", "parameters": {
        "type": "object", "properties": {"type": {"type": "string", "enum": ["amends", "relatesTo", "supersedes"]},
                                         "direction": {"type": "string"}, "other_adr": {"type": "string"},
                                         "evidence": {"type": "string"}},
        "required": ["type", "direction", "other_adr", "evidence"]}}},
         {"type": "function", "function": {"name": "decision", "parameters": {"type": "object", "properties": {}}}}]
    m = herramientas_para_modelo(h)
    assert list(m[0]["function"]["parameters"]["properties"]) == ["relation", "other_adr", "evidence"]
    assert m[0]["function"]["parameters"]["required"] == ["relation", "other_adr", "evidence"]
    assert m[1] == h[1] and "direction" in h[0]["function"]["parameters"]["properties"]   # el original no cambia
    for voz, (t, d) in VOZ.items():
        c = llamada_para_pipeline({"function": {"name": "adr_relation", "arguments": {"relation": voz, "other_adr": "x.md"}}})
        assert c["function"]["arguments"] == {"type": t, "direction": d, "other_adr": "x.md"}
    otra = {"function": {"name": "decision", "arguments": {"evidence": "e"}}}
    assert llamada_para_pipeline(otra) == otra
    print("adaptador OK")


if __name__ == "__main__" and "--probar-adaptador" in sys.argv:
    _probar()
    sys.exit(0)

import comun  # noqa: E402

modelo, sufijo = sys.argv[1], sys.argv[2]
PART = sys.argv[3] if len(sys.argv) > 3 else "desarrollo"
comun.MODELO = modelo
_chat = comun.chat
GEMMA = modelo.startswith("gemma")


def chat_otro(mensajes, *, herramientas=None, etiqueta="", registro=None, **extra):
    if not GEMMA:
        return _chat(mensajes, herramientas=herramientas, etiqueta=etiqueta, registro=registro, **extra)
    extra = {"think": False, **extra}                    # gemma4 razona por defecto; Qwen 2507 no tiene ese modo
    if not herramientas:
        return _chat(mensajes, etiqueta=etiqueta, registro=registro, **extra)
    hm = herramientas_para_modelo(herramientas)
    msgs, todas, vistas = list(mensajes), [], set()
    for turno in range(80):
        msg = _chat(msgs, herramientas=hm, etiqueta=f"{etiqueta}|t{turno}", registro=registro, **extra)
        nuevas = [c for c in (msg.get("tool_calls") or []) if json.dumps(c["function"], sort_keys=True) not in vistas]
        if not nuevas:                                   # contesto sin llamar, o solo repite llamadas
            break
        vistas.update(json.dumps(c["function"], sort_keys=True) for c in nuevas)
        todas += nuevas
        msgs.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": nuevas})
        msgs += [{"role": "tool", "tool_name": c["function"]["name"], "content": SEGUIR} for c in nuevas]
    return {"role": "assistant", "content": "", "tool_calls": [llamada_para_pipeline(c) for c in todas]}


comun.chat = chat_otro
import pipeline  # noqa: E402  (importa el chat ya parcheado)
pipeline.chat = chat_otro
from evaluar_b1 import _g, _out  # noqa: E402
sys.path.insert(0, str(comun.CORPUS / "anotacion"))
from csv_a_grafo import adr_id  # noqa: E402

H = _g(json.load(open(comun.CORPUS / "anotacion" / "gold_anotado.json", encoding="utf-8")))
anotados = [c for c, p in comun.particion().items() if p == PART and _out(H, adr_id(*c.split("|")), "hasDecisionStatement")]
print(len(anotados), "ADR anotados de", PART, "· modelo", modelo, "· sufijo", sufijo, flush=True)
solo = sys.argv[4] if len(sys.argv) > 4 else None
for c in anotados:
    if solo and solo not in c:
        continue
    sys.argv = ["pipeline.py", "--particion", PART, "--sufijo", sufijo, "--adr", c]
    pipeline.main()
