"""Experimento: extraccion con UNA LLAMADA A QWEN POR TIPO DE ENTIDAD (contexto acotado).

    python pipeline_por_entidad.py --particion desarrollo --sufijo por_entidad [--limite N] [--adr repo|archivo.md]
    python pipeline_por_entidad.py --particion desarrollo --sufijo por_entidad_contraste --contraste

Hipotesis: Qwen3-4B omite o confunde categorias porque la llamada de extraer_entidades de pipeline.py
lleva a la vez el codebook entero, las 12 funciones y el ADR (mediana 4 682 tokens de entrada en
desarrollo v1.3, frente a unos 500 del ADR). Aqui ese nodo se sustituye por 12 llamadas, una por
funcion, y cada una recibe solo lo necesario para esa entidad:
  - sistema: SISTEMA_BASE + reglas generales del codebook + la seccion del codebook de ESA categoria
    (alternative y status no tienen seccion: solo la descripcion de su funcion, como en v1.3);
  - herramientas: solo esa funcion;
  - usuario: el ADR y la orden de registrar solo esa categoria.
Todo lo demas es pipeline.py v1.3 sin cambios (anclar, extraer_relaciones, escribir, validar y
corregir, que sigue recibiendo el codebook completo): la unica variable es el nodo de extraccion.
pipeline.py no se modifica; este script sustituye el nodo en memoria antes de construir el grafo.
Coste esperado: 12 prefills cortos en vez de uno largo; se mide en registros/pipeline_<sufijo>.jsonl.
"""
from __future__ import annotations

import re

import pipeline as p
from comun import chat


def _secciones():
    """{categoria: texto de su seccion} y las reglas generales, de la misma parte del codebook que usa v1.3."""
    t = p.codebook()
    partes = re.split(r"(?m)^## ", t)
    secc = {}
    for parte in partes:
        if not parte.strip():
            continue
        titulo, _, cuerpo = parte.partition("\n")
        secc[titulo.strip()] = f"## {titulo.strip()}\n{cuerpo.strip()}"
    generales = secc.pop("General rules")
    return generales, secc


GENERALES, SECCION = _secciones()
HERRAMIENTA = {h["function"]["name"]: h for h in p.HERRAMIENTAS_ENTIDADES}

# Variante --contraste (2026-11-25): cada llamada lleva ademas UNA linea por cada una de las otras 11 categorias,
# para que Qwen pueda aplicar G3 (un fragmento, una categoria) sin recibir el codebook entero. La linea es la
# «Definition» de la seccion del codebook; alternative y status no tienen seccion: primera frase de su funcion.
CONTRASTE = False


def _definicion(funcion: str) -> str:
    if funcion in SECCION:
        m = re.search(r"\*\*Definition\.\*\*\s*(.+?)(?=\n- \*\*|\Z)", SECCION[funcion], re.S)
        return " ".join(m.group(1).split())
    return re.split(r"(?<=\.)\s+(?=[A-Z])", HERRAMIENTA[funcion]["function"]["description"])[0]   # no corta en «e.g. 'X'»


def sistema_de(funcion: str) -> str:
    s = p.SISTEMA_BASE + "\n\nFollow the codebook below. One entry is one call.\n\n=== CODEBOOK ===\n" + GENERALES
    if funcion in SECCION:
        s += "\n\n" + SECCION[funcion]
    if CONTRASTE:
        s += (f"\n\n=== OTHER CATEGORIES (recorded in other requests) ===\nA fragment that fits one of these better is "
              f"NOT a `{funcion}`: do not record it here.\n"
              + "\n".join(f"- {g}: {_definicion(g)}" for g in p.FUNCIONES_ENTIDAD if g != funcion))
    return s


def pedido_de(st, funcion: str) -> str:
    return (f"{p._pedido(st)}\n\n"
            f"Record ONLY the `{funcion}` elements of this ADR by calling the function `{funcion}`, one call per entry. "
            f"Other kinds of elements are recorded in separate requests: ignore them here. "
            f"If the ADR has no `{funcion}` element, do not call the function.")


def nodo_extraer_entidades(st: p.Estado) -> p.Estado:
    crudas = []
    for f in p.FUNCIONES_ENTIDAD:
        msg = chat([{"role": "system", "content": sistema_de(f)}, {"role": "user", "content": pedido_de(st, f)}],
                   herramientas=[HERRAMIENTA[f]], registro=st["registro"],
                   etiqueta=f"entidades:{f}|{st['repo']}|{st['archivo']}|1")
        crudas += [c for c in p._llamadas(msg) if c["funcion"] == f]   # una funcion no ofrecida se ignora
    return {"crudas": crudas, "intentos": 1}


p.nodo_extraer_entidades = nodo_extraer_entidades   # construir_pipeline lo busca en el modulo al compilar

if __name__ == "__main__":
    import sys
    if "--contraste" in sys.argv:
        sys.argv.remove("--contraste")
        CONTRASTE = True
    p.main()
