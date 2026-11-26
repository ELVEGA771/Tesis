"""Anotador automatico independiente: Gemini anota a ciegas los 45 ADR del subconjunto.

    python anotar_gemini.py                         # los 16 repositorios
    python anotar_gemini.py --solo CivicDataLab/up-fiscal-data
    python anotar_gemini.py --modelo gemini-3.8-flash --rehacer

Mitiga el sesgo de anotador unico (retroalimentacion del 05-10, punto 2); no
sustituye a una segunda persona y asi se declara en la tesis. El acuerdo con el
gold congelado lo calcula acuerdo.py.

A ciegas: recibe guia_anotacion.md + criterios_anotacion.md y el texto de los
ADR. Una llamada por repositorio, con todos sus ADR del subconjunto, para que pueda
dar el mismo tema a los que tratan lo mismo y declarar relaciones entre ellos.

Como el anotador humano veia en vivo si una evidencia era literal, cada
respuesta se valida con csv_a_grafo.construir() + conformidad y los problemas
se le devuelven hasta CORRECCIONES veces. Se guardan la primera respuesta y la
final, para reportar las dos.

Salidas en segundo_anotador/: anotaciones_gemini.csv (y _intento1.csv), con las
mismas 15 columnas que la hoja; gemini_anotado.json; respuestas/<repo>.json con
los mensajes, las respuestas crudas y los tokens; corrida.json con la
configuracion y los SHA-256 de las instrucciones.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import time
from datetime import date
from typing import Literal

import networkx as nx
from pydantic import BaseModel

from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent / "Prototipo"))  # comun.py y evaluar_b1.py
from comun import CORPUS, particion, texto_adr  # noqa: E402

sys.path.insert(0, str(CORPUS / "anotacion"))
from csv_a_grafo import COLUMNAS, construir, escribir_hoja, fechas_manifiesto  # noqa: E402
from conformidad import comprobar  # noqa: E402

SALIDA = AQUI / "segundo_anotador"                       # v1: guia + criterios (anotacion del 17-10)
SALIDA_CODEBOOK = AQUI / "segundo_anotador_codebook"     # v1.2: guia + criterios + codebook
GUIA = CORPUS / "anotacion" / "guia_anotacion.md"
CRITERIOS = CORPUS / "anotacion" / "criterios_anotacion.md"
CODEBOOK = CORPUS / "anotacion" / "codebook.md"
MODELO = "gemini-3.8-flash"
OPCIONES = {"temperature": 0, "seed": 42, "max_output_tokens": 32768}
CORRECCIONES = 2


class Fila(BaseModel):
    archivo: str
    elemento: Literal["estado", "decision", "alternativa", "driver", "tema", "relacion", "contexto",
                      "problema", "justificacion", "consecuencia", "argumento", "confirmacion",
                      "participante", "info_adicional", "fecha"]
    evidencia: str
    valor: str
    elegida: str
    estado_normalizado: str
    polaridad: str
    alternativa: str
    rol: str
    tipo_relacion: str
    adr_nuevo: str
    adr_afectado: str
    nota: str


class Respuesta(BaseModel):
    filas: list[Fila]


SISTEMA = """Eres un anotador experto de Architecture Decision Records (ADR). Anotas a ciegas, \
de forma independiente, un subconjunto de ADR siguiendo exactamente la guia y los criterios \
que siguen. Tu anotacion se comparara con la de otro anotador para medir el acuerdo.

Diferencias con la situacion que describe la guia:
- No hay herramienta ni hoja precargada: produces tu todas las filas. Tampoco hay relaciones \
ni filas driver precargadas: identifica tu las relaciones (solo con referencia explicita) y los \
criterios de decision.
- Ignora lo que la guia dice sobre la herramienta, Excel, csv_a_grafo.py, el ritmo y el \
test-retest. Las columnas repo y cadena no existen en tu salida.

Formato de cada fila:
- evidencia: fragmento contiguo copiado LITERALMENTE del ADR (una linea o una frase), sin el \
rotulo del campo, sin corregir erratas y sin quitar el markdown que tenga. Se comprueba \
automaticamente que aparezca tal cual en el fichero.
- Cada ADR tiene exactamente una fila decision (con evidencia y valor) y una fila tema (con valor).
- Las columnas que no apliquen al elemento van como cadena vacia.
- relacion: adr_nuevo y adr_afectado son nombres de fichero de la lista de ficheros del repositorio.
- argumento: la columna alternativa repite exactamente la evidencia (o el valor) de la fila \
alternativa del mismo ADR a la que pertenece.

=== GUIA DE ANOTACION ===
{guia}

=== CRITERIOS ACORDADOS (prevalecen sobre la guia) ===
{criterios}
"""

# v1.2: se anade el codebook (misma parte operativa que recibe Qwen en Prototipo/pipeline.py). SISTEMA queda
# igual para que la v1 se pueda reproducir con --sin-codebook y conserve su SHA-256.
SISTEMA_CODEBOOK = SISTEMA + """
=== CODEBOOK (prevalece sobre la guia y los criterios en las categorias que define) ===
Las categorias del codebook corresponden a estos valores de la columna elemento: context = contexto, problem = problema, decision = decision, justification = justificacion, additional_information = info_adicional, consequence = consecuencia, argument = argumento, decision_driver = driver, participant = participante, confirmation = confirmacion. Una entrada del codebook es una fila.

{codebook}
"""


def codebook() -> str:
    """Parte operativa del codebook (desde «## General rules»), igual que en pipeline.codebook()."""
    t = CODEBOOK.read_text(encoding="utf-8")
    return t[t.index("## General rules"):].strip()


def sha(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def subconjunto(part: str | None = None) -> dict[str, list[str]]:
    """ADR del subconjunto por repositorio; con part, solo los de esa particion."""
    por_repo: dict[str, list[str]] = {}
    p = particion() if part else {}
    for r in csv.DictReader(open(CORPUS / "anotacion_subset.csv", encoding="utf-8")):
        if not part or p[f"{r['repo']}|{r['filename']}"] == part:
            por_repo.setdefault(r["repo"], []).append(r["filename"])
    return {k: sorted(v) for k, v in sorted(por_repo.items())}


def mensaje_repo(repo: str, archivos: list[str]) -> str:
    todos = sorted(p.name for p in (CORPUS / "adr" / repo.replace("/", "__")).glob("*.md"))
    partes = [f"Repositorio: {repo}",
              "Ficheros ADR de este repositorio en el corpus: " + ", ".join(todos),
              f"Anota estos {len(archivos)} ADR (cada fila lleva en archivo el nombre de su fichero):"]
    for a in archivos:
        partes.append(f"<<<ADR archivo={a}>>>\n{texto_adr(repo, a)}\n<<<FIN ADR {a}>>>")
    return "\n\n".join(partes)


def a_filas(repo: str, resp: Respuesta) -> list[dict]:
    filas = []
    for f in resp.filas:
        d = {c: "" for c in COLUMNAS} | f.model_dump() | {"repo": repo, "cadena": ""}
        for c in COLUMNAS:
            d[c] = d[c] if c == "evidencia" else d[c].strip()
        filas.append(d)
    return filas


def validar(repo: str, archivos: list[str], filas: list[dict], fechas) -> tuple[list[str], dict]:
    """Problemas que se le devuelven al modelo y metricas de fundamentacion del repositorio."""
    avisos = []
    for i, f in enumerate(filas):
        if f["archivo"] not in archivos:
            avisos.append(f"fila {i} ({f['archivo']}, {f['elemento']}): archivo fuera de la lista a anotar")
    for a in archivos:
        n = sum(1 for f in filas if f["archivo"] == a and f["elemento"] == "decision" and f["evidencia"].strip())
        if n != 1:
            avisos.append(f"{a}: tiene {n} filas decision con evidencia; debe tener exactamente una")
    G, problemas, _ = construir(filas, fechas)
    avisos += [f"fila {i} ({filas[i]['archivo']}, {filas[i]['elemento']}): {p}" for i, p in problemas]
    hallazgos, met = comprobar(G, CORPUS / "adr")
    avisos += [f"{h.tipo} {h.nodo}: {h.mensaje}" for h in hallazgos if h.severidad == "error"]
    return avisos, met


def anotar_repo(cliente, tipos, modelo: str, sistema: str, repo: str, archivos: list[str], fechas) -> dict:
    contenidos = [tipos.Content(role="user", parts=[tipos.Part.from_text(text=mensaje_repo(repo, archivos))])]
    config = tipos.GenerateContentConfig(system_instruction=sistema, response_mime_type="application/json",
                                         response_schema=Respuesta, **OPCIONES)
    intentos = []
    for k in range(CORRECCIONES + 1):
        t0 = time.perf_counter()
        r = cliente.models.generate_content(model=modelo, contents=contenidos, config=config)
        seg = time.perf_counter() - t0
        fin = r.candidates[0].finish_reason.name if r.candidates and r.candidates[0].finish_reason else None
        uso = r.usage_metadata
        registro = {"intento": k + 1, "segundos": round(seg, 2), "finish_reason": fin,
                    "modelo": r.model_version or modelo,
                    "tokens_entrada": getattr(uso, "prompt_token_count", None),
                    "tokens_salida": getattr(uso, "candidates_token_count", None),
                    "tokens_razonamiento": getattr(uso, "thoughts_token_count", None),
                    "respuesta": r.text}
        try:
            filas = a_filas(repo, Respuesta.model_validate_json(r.text or ""))
            avisos, met = validar(repo, archivos, filas, fechas)
        except ValueError as e:
            filas, met = [], {}
            avisos = [f"la respuesta no es JSON valido con el esquema pedido ({fin}): {str(e)[:300]}"]
        registro |= {"filas": filas, "problemas": avisos, "fundamentacion": met}
        intentos.append(registro)
        print(f"  {repo}: intento {k + 1}, {len(filas)} filas, {len(avisos)} problemas, {seg:.0f} s")
        if not avisos or k == CORRECCIONES:
            break
        contenidos += [tipos.Content(role="model", parts=[tipos.Part.from_text(text=r.text or "")]),
                       tipos.Content(role="user", parts=[tipos.Part.from_text(text=(
                           "La validacion automatica encontro estos problemas:\n- " + "\n- ".join(avisos)
                           + "\n\nDevuelve la anotacion completa de los mismos ADR corregida (todas las "
                           "filas, no solo las corregidas). Copia cada evidencia literalmente del ADR."))])]
    return {"repo": repo, "archivos": archivos, "intentos": intentos}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--modelo", default=MODELO)
    ap.add_argument("--solo", help="anota solo este repositorio (prueba)")
    ap.add_argument("--rehacer", action="store_true", help="vuelve a llamar aunque exista la respuesta guardada")
    ap.add_argument("--sin-codebook", action="store_true",
                    help="v1 (guia + criterios), en segundo_anotador/; por defecto v1.2 con codebook, en "
                         "segundo_anotador_codebook/")
    ap.add_argument("--particion", choices=("desarrollo", "prueba"),
                    help="anota solo los ADR de esa particion (ajustar con desarrollo antes de tocar prueba)")
    args = ap.parse_args()
    salida = SALIDA if args.sin_codebook else SALIDA_CODEBOOK
    if not any(os.environ.get(v) for v in ("GEMINI_API_KEY", "GOOGLE_API_KEY")):
        sys.exit('Falta la clave. En PowerShell: $env:GEMINI_API_KEY = "..."')

    from google import genai
    from google.genai import types
    cliente = genai.Client(http_options=types.HttpOptions(retry_options=types.HttpRetryOptions(
        attempts=6, initial_delay=5, max_delay=120, http_status_codes=[408, 429, 500, 502, 503, 504])))

    guia, criterios = GUIA.read_text(encoding="utf-8"), CRITERIOS.read_text(encoding="utf-8")
    cb = "" if args.sin_codebook else codebook()
    sistema = (SISTEMA.format(guia=guia, criterios=criterios) if args.sin_codebook
               else SISTEMA_CODEBOOK.format(guia=guia, criterios=criterios, codebook=cb))
    (salida / "respuestas").mkdir(parents=True, exist_ok=True)
    fechas = fechas_manifiesto()
    repos = subconjunto(args.particion)
    if args.solo:
        repos = {args.solo: repos[args.solo]}

    for repo, archivos in repos.items():
        f = salida / "respuestas" / (repo.replace("/", "__") + ".json")
        if f.exists() and not args.rehacer:
            print(f"  {repo}: ya anotado (usa --rehacer para repetir)")
            continue
        res = anotar_repo(cliente, types, args.modelo, sistema, repo, archivos, fechas)
        f.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")

    (salida / "corrida.json").write_text(json.dumps({
        "fecha": date.today().isoformat(), "modelo": args.modelo, **OPCIONES,
        "correcciones_max": CORRECCIONES, "sdk_google_genai": genai.__version__, "particion": args.particion,
        "sha256_guia": sha(guia), "sha256_criterios": sha(criterios), "sha256_sistema": sha(sistema),
        **({} if args.sin_codebook else {"sha256_codebook": sha(cb)}),
    }, indent=1), encoding="utf-8")
    juntar(fechas, salida, args.particion)


def juntar(fechas, salida=SALIDA, part=None):
    """Une las respuestas guardadas en la hoja y el grafo del anotador automatico."""
    todos = subconjunto(part)
    for nombre, cual in (("anotaciones_gemini_intento1.csv", 0), ("anotaciones_gemini.csv", -1)):
        filas, faltan = [], []
        for repo in todos:
            f = salida / "respuestas" / (repo.replace("/", "__") + ".json")
            if not f.exists():
                faltan.append(repo)
                continue
            filas += json.load(open(f, encoding="utf-8"))["intentos"][cual]["filas"]
        escribir_hoja(filas, salida / nombre)
        G, problemas, _ = construir(filas, fechas)
        hallazgos, met = comprobar(G, CORPUS / "adr")
        errores = [h for h in hallazgos if h.severidad == "error"]
        print(f"\n{nombre}: {len(filas)} filas | {len(problemas)} problemas en la hoja | "
              f"{len(errores)} errores de conformidad | fundamentadas {met['grounded_ok']}/{met['grounded_total']}"
              + (f" | faltan {len(faltan)} repositorios" if faltan else ""))
        if cual == -1:
            data = nx.node_link_data(G, edges="links")
            (salida / "gemini_anotado.json").write_text(json.dumps(data, indent=1, ensure_ascii=False),
                                                        encoding="utf-8")


if __name__ == "__main__":
    main()
