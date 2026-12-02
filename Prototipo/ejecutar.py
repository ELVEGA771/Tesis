"""Lanzador de los scripts del prototipo.

Los scripts estan repartidos en subcarpetas (construccion/, recuperacion/, evaluacion/, ...), pero se importan
entre si por su nombre (`import comparar`, `from rag import ...`), tal como se ejecutaron en los experimentos.
Este lanzador pone todas las subcarpetas en sys.path, se situa en Prototipo/ y ejecuta el script pedido como
programa principal. Asi los scripts no se modifican y sus huellas sha256 siguen siendo las de congelados/*.json.

Uso:
    python ejecutar.py                                  # lista los scripts por carpeta
    python ejecutar.py comparar --particion prueba      # por nombre (sin .py)
    python ejecutar.py evaluacion/comparar.py --particion prueba
"""
import ast
import os
import runpy
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
CARPETAS = ["construccion", "recuperacion", "evaluacion", "analisis", "ablaciones", "herramientas"]


def scripts():
    return {p.stem: p for c in CARPETAS for p in sorted((RAIZ / c).glob("*.py"))}


def resumen(p):
    doc = ast.get_docstring(ast.parse(p.read_text(encoding="utf-8"))) or ""
    return doc.strip().splitlines()[0] if doc.strip() else ""


def listar():
    print(__doc__.split("\n\n")[0])
    for c in CARPETAS:
        print(f"\n{c}/")
        for p in sorted((RAIZ / c).glob("*.py")):
            print(f"  {p.stem:<28} {resumen(p)[:90]}")


def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        listar()
        return
    nombre, resto = sys.argv[1], sys.argv[2:]
    ruta = (RAIZ / nombre) if nombre.endswith(".py") else scripts().get(nombre)
    if ruta is None or not ruta.is_file():
        sys.exit(f"No existe el script «{nombre}». Ejecuta `python ejecutar.py` para ver la lista.")
    sys.path[:0] = [str(RAIZ)] + [str(RAIZ / c) for c in CARPETAS]
    os.chdir(RAIZ)
    sys.argv = [str(ruta), *resto]
    runpy.run_path(str(ruta), run_name="__main__")


if __name__ == "__main__":
    main()
