"""Calibracion de UMBRAL_ANCLA (pipeline.anclar) con la particion de DESARROLLO.

    python calibrar_ancla.py

Dos fuentes:
  1. Evidencias crudas reales de Qwen (antes de anclar) de las corridas de desarrollo:
     datos/grafos/desarrollo_v0_sin_anclaje (sin anclaje, todas las llamadas) y el campo
     "crudas" del historial de las corridas que lo guardan (desarrollo_crudas). Se listan las
     no literales con su mejor fragmento para etiquetarlas a mano.
     Etiquetado del 2026-10-22: todas las correctas >= 0.92 (diferencias de Markdown);
     todas las incorrectas <= 0.52, salvo home-assistant 0018-supported-databases
     (relation, 0.82): Qwen anadio "which is covered in ADR-0012" a una frase que solo alude
     a la decision de instalacion; regla (q) de la guia: una cita sin declaracion no es
     relatesTo -> incorrecta.
  2. Conjunto controlado: evidencias del gold de desarrollo (>= 4 palabras) con perturbaciones
     de etiqueta conocida. Deben anclarse al mismo pasaje: sin_markdown, borra_1, borra_2,
     inserta_1. No deben anclarse: une_dos_frases (solo si ancla a texto fuera de la
     evidencia original) y otro_adr. Aparte, negacion y otra_opcion: ningun umbral
     lexico las separa (el anclaje protege la fundamentacion, no el significado).
Se elige el umbral que maximiza J = TPR + TNR - 1 en el conjunto controlado, comprobando
que en los datos reales no rechaza ninguna correcta.
"""
from __future__ import annotations

import csv
import difflib
import json
import random
import re

import pipeline
from comun import CORPUS, DATOS, particion, texto_adr

UMBRALES = [0.70, 0.75, 0.78, 0.80, 0.82, 0.85, 0.88, 0.90, 0.92]
norm = lambda s: re.sub(r"\s+", " ", s or "").strip().lower()  # noqa: E731


def _mejor(texto, ev):
    """Mejor fragmento y similitud sin aplicar el umbral."""
    u, pipeline.UMBRAL_ANCLA = pipeline.UMBRAL_ANCLA, 0.0
    try:
        return pipeline.anclar(texto, ev)
    finally:
        pipeline.UMBRAL_ANCLA = u


def crudas_reales():
    vistas, out = set(), []
    for d in ["desarrollo_v0_sin_anclaje", "desarrollo_crudas"]:
        for f in sorted((DATOS / "grafos" / d).glob("*.json")):
            J = json.load(open(f, encoding="utf-8"))
            if not J["filas"]:
                continue
            repo, archivo = J["filas"][0]["repo"], J["filas"][0]["archivo"]
            for h in J["historial"]:
                for c in h["llamadas"] if d.endswith("sin_anclaje") else h.get("crudas", []):
                    ev = c.get("evidence", c.get("evidencia", "")) or ""
                    k = (repo, archivo, norm(ev))
                    if not k[2] or k in vistas:
                        continue
                    vistas.add(k)
                    frag, sim = _mejor(texto_adr(repo, archivo), ev)
                    if sim < 0.999:
                        out.append({"adr": f"{repo}|{archivo}", "funcion": c["funcion"], "sim": sim,
                                    "evidencia": ev, "fragmento": frag})
    return len(vistas), out


def controlado():
    rnd = random.Random(42)
    part = particion()
    gold = [r for r in csv.DictReader(open(CORPUS / "anotacion" / "anotaciones.csv", encoding="utf-8-sig"), delimiter=";")
            if part.get(f"{r['repo']}|{r['archivo']}") == "desarrollo" and len(r["evidencia"].split()) >= 4]
    por_adr = {}
    for r in gold:
        por_adr.setdefault((r["repo"], r["archivo"]), []).append(r)

    def borrar(s, k):
        w = s.split()
        for _ in range(min(k, len(w) - 3)):
            w.pop(rnd.randrange(1, len(w) - 1))
        return " ".join(w)

    def insertar(s):
        w = s.split()
        w.insert(rnd.randrange(1, len(w)), rnd.choice(["the", "also", "we", "this"]))
        return " ".join(w)

    def negar(s):
        m = re.search(r"\b(is|are|will|should|can|must|was|were)\b", s)
        return s[:m.end()] + " not" + s[m.end():] if m else "We will not " + s[0].lower() + s[1:]

    filas = []
    for r in gold:
        ev, t = r["evidencia"], texto_adr(r["repo"], r["archivo"])
        var = [("pos", "sin_markdown", re.sub(r"[`*_\[\]]|\]\[[^\]]*\]|\([^)]*https?[^)]*\)", "", ev)),
               ("pos", "borra_1", borrar(ev, 1)), ("pos", "borra_2", borrar(ev, 2)), ("pos", "inserta_1", insertar(ev))]
        otras = [x for x in por_adr[(r["repo"], r["archivo"])]
                 if x is not r and norm(x["evidencia"]) not in norm(ev) and norm(ev) not in norm(x["evidencia"])]
        if otras:
            a, b = ev.split(), rnd.choice(otras)["evidencia"].split()
            var.append(("neg", "une_dos_frases", " ".join(a[:max(2, len(a) // 2)]) + " ... " + " ".join(b[len(b) // 2:])))
        var.append(("neg", "otro_adr", rnd.choice([x for x in gold if (x["repo"], x["archivo"]) != (r["repo"], r["archivo"])])["evidencia"]))
        var.append(("sem", "negacion", negar(ev)))
        for clase, tipo, v in var:
            if clase == "pos" and norm(v) == norm(ev):
                continue
            frag, sim = _mejor(t, v)
            f, o = norm(frag), norm(ev)
            if clase == "pos":
                ok = bool(f) and (f in o or o in f or difflib.SequenceMatcher(None, f, o).ratio() >= 0.9)
            elif tipo == "une_dos_frases" and f and f in o:
                continue                     # ancla a una parte de la evidencia original: inocua
            else:
                ok = False
            filas.append({"clase": clase, "tipo": tipo, "sim": sim, "ok": ok})
    return len(gold), filas


def main():
    n, reales = crudas_reales()
    print(f"1. Crudas reales de desarrollo: {n} unicas, {len(reales)} no literales")
    for r in sorted(reales, key=lambda r: r["sim"]):
        print(f"  {r['sim']:.3f} {r['funcion']:<16} {r['adr'][:60]}\n      QWEN: {r['evidencia'][:110]!r}\n      ADR : {(r['fragmento'] or '')[:110]!r}")

    n, F = controlado()
    pos = [f for f in F if f["clase"] == "pos"]
    neg = [f for f in F if f["clase"] == "neg"]
    print(f"\n2. Conjunto controlado: {n} evidencias del gold, {len(F)} variantes")
    for tipo in ["sin_markdown", "borra_1", "borra_2", "inserta_1", "une_dos_frases", "otro_adr", "negacion"]:
        s = sorted(f["sim"] for f in F if f["tipo"] == tipo)
        print(f"  {tipo:<15} n={len(s):>3}  min {s[0]:.2f}  p10 {s[len(s) // 10]:.2f}  mediana {s[len(s) // 2]:.2f}  max {s[-1]:.2f}")
    print(f"\n  {'umbral':>6} {'TPR':>6} {'TNR':>6} {'J':>6}  {'negacion rechazada':>18}  {'reales: correctas rechazadas':>28}")
    neg_sem = [f for f in F if f["tipo"] == "negacion"]
    for u in UMBRALES:
        tpr = sum(f["sim"] >= u and f["ok"] for f in pos) / len(pos)
        tnr = sum(f["sim"] < u for f in neg) / len(neg)
        corr_rech = sum(1 for r in reales if 0.9 <= r["sim"] < u)      # correctas reales: todas >= 0.92
        print(f"  {u:>6.2f} {tpr:>6.3f} {tnr:>6.3f} {tpr + tnr - 1:>6.3f}  {sum(f['sim'] < u for f in neg_sem) / len(neg_sem):>18.2f}  {corr_rech:>28}")
    print(f"\nUMBRAL_ANCLA actual: {pipeline.UMBRAL_ANCLA}")


if __name__ == "__main__":
    main()
