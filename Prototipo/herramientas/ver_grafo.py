"""Visor del grafo de un ADR: convierte el JSON de datos/grafos/<particion> en una pagina HTML interactiva.

Por defecto muestra solo las instancias (ADR, repositorio, sentencias, alternativas, relaciones) y oculta
el esquema (clases, propiedades, restricciones) y los individuos fijos que nadie usa. El texto de cada
nodo (evidencia, resumen, estado) aparece al pasar el raton.

    python ver_grafo.py datos/grafos/demo/adr_<repo>__<archivo>.json
    python ver_grafo.py --adr "home-assistant/architecture|0002-minimum-supported-python-version.md" --carpeta prueba
"""
from __future__ import annotations

import argparse
import html
import json
import webbrowser
from pathlib import Path

from comun import DATOS
from pipeline import nodo_adr

ESQUEMA = {"Class", "ObjectProperty", "DatatypeProperty", "Restriction", "Datatype"}
FIJOS = {"NormalizedStatus", "RelationType"}   # individuos del esquema: se muestran solo si algo los usa
COLORES = {"Repository": "#9aa5b1", "ADR": "#4c6ef5", "DecisionStatement": "#e8590c", "Alternative": "#2f9e44",
           "StatusStatement": "#ae3ec9", "NormalizedStatus": "#ae3ec9", "RelationshipStatement": "#c92a2a",
           "RelationType": "#c92a2a"}


def _etiqueta(n, adr):
    corto = n["id"].removeprefix(adr + "_") if adr and n["id"].startswith(adr + "_") else n["id"]
    nombre = n.get("alternativeName") or n.get("fileName") or n.get("repositoryName") or corto
    return f"{n['type']}\n{nombre}" if nombre != n["id"] else f"{n['type']}\n{corto}"


def pagina(datos: dict, titulo: str, esquema: bool = False) -> str:
    g = datos["grafo"]
    usados = {x for l in g["links"] for x in (l["source"], l["target"])}
    nodos = [n for n in g["nodes"] if esquema or (n.get("type") not in ESQUEMA
                                                  and (n.get("type") not in FIJOS or n["id"] in usados))]
    ids = {n["id"] for n in nodos}
    adr = next((n["id"] for n in nodos if n.get("type") == "ADR" and n.get("title")), "")
    vn = [{"id": n["id"], "label": _etiqueta(n, adr), "color": COLORES.get(n.get("type"), "#f08c00"),
           "title": "\n".join(f"{k}: {v}" for k, v in n.items())} for n in nodos]
    ve = [{"from": l["source"], "to": l["target"], "label": l.get("relation", l.get("key", ""))}
          for l in g["links"] if l["source"] in ids and l["target"] in ids]
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(titulo)}</title>
<script src="https://unpkg.com/vis-network@9.1.9/standalone/umd/vis-network.min.js"></script>
<style>body{{margin:0;font-family:sans-serif;background:#fff}}#g{{width:100vw;height:92vh}}
p{{margin:8px 16px;font-size:14px}}</style></head><body>
<p><b>{html.escape(titulo)}</b> · {len(vn)} nodos, {len(ve)} aristas · pasa el raton por un nodo para ver su evidencia</p>
<div id="g"></div><script>
new vis.Network(document.getElementById("g"),
  {{nodes: new vis.DataSet({json.dumps(vn, ensure_ascii=False)}), edges: new vis.DataSet({json.dumps(ve, ensure_ascii=False)})}},
  {{nodes: {{shape: "box", font: {{color: "#fff", multi: true}}, margin: 8}},
   edges: {{arrows: "to", font: {{size: 11, align: "middle"}}, smooth: {{type: "dynamic"}}}},
   physics: {{solver: "forceAtlas2Based", stabilization: {{iterations: 300}}}}}});
</script></body></html>"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("json", nargs="?", help="ruta al JSON de un ADR en datos/grafos/...")
    ap.add_argument("--adr", help="repo|archivo.md (en lugar de la ruta)")
    ap.add_argument("--carpeta", default="desarrollo", help="subcarpeta de datos/grafos (p. ej. prueba, demo)")
    ap.add_argument("--esquema", action="store_true", help="mostrar tambien las clases y propiedades del esquema")
    args = ap.parse_args()
    ruta = Path(args.json) if args.json else DATOS / "grafos" / args.carpeta / f"{nodo_adr(*args.adr.split('|', 1))}.json"
    sal = ruta.with_suffix(".html")
    sal.write_text(pagina(json.loads(ruta.read_text(encoding="utf-8")), ruta.stem, args.esquema), encoding="utf-8")
    print(sal)
    webbrowser.open(sal.resolve().as_uri())


if __name__ == "__main__":
    main()
