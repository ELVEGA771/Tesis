"""Nivel de evidencia temporal (regla O1, E1/E2) de cada par de reemplazo valido.

    python evidencia_temporal.py [--clones _clones]

Para cada par valido de ground_truth_reemplazos.csv (A reemplazado por B):

  E1  el commit que introduce el enlace explicito: el primero que deja en el fichero
      de A una mencion de reemplazo (supersed/replac) o, si B ya nace declarando el
      reemplazo, el commit que crea B. Cuenta como E1 si ese commit es posterior al
      que creo A (si no, el enlace llego en la misma importacion que A).
  E2  si no hay E1: la creacion de B, siempre que B se haya creado en un commit
      posterior al de A.
  -   sin evidencia: A y B llegaron en el mismo commit (importacion en bloque).

Escribe evidencia_temporal.csv. Solo lee el historial con git (los clones no tienen
checkout); con --filter=blob:none git descarga los blobs que necesita. Se siguen
los renombres de cada fichero (git log --follow).
"""
import argparse
import csv
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
MENCION = re.compile(r"supers[ae]d|replac", re.I)


def git(d, *args):
    r = subprocess.run(["git", "-C", str(d), *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.stdout.strip() if r.returncode == 0 else ""


def commits(d, ruta):
    """(sha, fecha, ruta en ese commit) de los commits que tocan el fichero, del mas antiguo al mas reciente,
    siguiendo los renombres (varios repos renumeraron o movieron sus ADR). --follow no se combina con
    --reverse porque git pierde entonces los renombres: se invierte la lista aqui."""
    out = git(d, "log", "--follow", "--name-only", "--format=@%H %as", "--", ruta)
    res, actual = [], None
    for l in out.splitlines():
        if l.startswith("@"):
            actual = l[1:].split()
        elif l.strip() and actual:
            res.append((actual[0], actual[1], l.strip()))
            actual = None
    return res[::-1]


def contenido(d, sha, ruta):
    return git(d, "show", f"{sha}:{ruta}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clones", default=str(HERE / "_clones"))
    args = ap.parse_args()
    rutas = {(r["repo"], r["filename"]): r for r in csv.DictReader(open(HERE / "fechas_git.csv", encoding="utf-8"))}
    pares = [r for r in csv.DictReader(open(HERE / "ground_truth_reemplazos.csv", encoding="utf-8")) if r["veredicto"] == "valido"]
    filas = []
    for p in pares:
        d = Path(args.clones) / p["repo"].replace("/", "__")
        fa, fb = rutas[(p["repo"], p["adr_reemplazado"])], rutas[(p["repo"], p["adr_nuevo"])]
        num_b = int(re.match(r"\d+", p["adr_nuevo"]).group()) if re.match(r"\d+", p["adr_nuevo"]) else None
        num_a = int(re.match(r"\d+", p["adr_reemplazado"]).group()) if re.match(r"\d+", p["adr_reemplazado"]) else None
        ca = commits(d, fa["ruta_en_repo"])
        cb = commits(d, fb["ruta_en_repo"])
        sha_a, fecha_a = ca[0][:2] if ca else (fa["sha_registro"], fa["fecha_registro"])
        sha_b, fecha_b = cb[0][:2] if cb else (fb["sha_registro"], fb["fecha_registro"])
        e1 = None
        # (a) primer commit de A que contiene una mencion de reemplazo que nombra a B
        for sha, fecha, ruta in ca:
            t = contenido(d, sha, ruta)
            if MENCION.search(t) and (num_b is None or num_b in {int(x) for x in re.findall(r"\d+", t)}):
                e1 = (sha, fecha, "A")
                break
        # (b) B nace declarando que reemplaza a A
        if cb:
            t = contenido(d, sha_b, cb[0][2])
            if MENCION.search(t) and (num_a is None or num_a in {int(x) for x in re.findall(r"\d+", t)}):
                if e1 is None or fecha_b < e1[1]:
                    e1 = (sha_b, fecha_b, "B")
        if e1 and e1[0] != sha_a:
            nivel, fecha, sha = "E1", e1[1], e1[0]
        elif sha_b != sha_a:
            nivel, fecha, sha = "E2", fecha_b, sha_b
        else:
            nivel, fecha, sha = "", "", ""
        filas.append({"repo": p["repo"], "cadena_id": p["cadena_id"], "adr_reemplazado": p["adr_reemplazado"],
                      "adr_nuevo": p["adr_nuevo"], "nivel": nivel or "sin_evidencia", "fecha_reemplazo": fecha,
                      "sha_evidencia": sha, "enlace_en": e1[2] if e1 and nivel == "E1" else ""})
    with open(HERE / "evidencia_temporal.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(filas[0]))
        w.writeheader()
        w.writerows(filas)
    print("pares:", Counter(f["nivel"] for f in filas))
    por_cadena = defaultdict(set)
    for f in filas:
        por_cadena[f["cadena_id"]].add(f["nivel"])
    resumen = Counter("E1" if n == {"E1"} else "sin_evidencia" if n == {"sin_evidencia"}
                      else "E2" if "sin_evidencia" not in n else "mixta" for n in por_cadena.values())
    print("cadenas (peor nivel de sus pares):", resumen, "total", len(por_cadena))


if __name__ == "__main__":
    main()
