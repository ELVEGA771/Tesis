"""Preguntas de porque (CQJ): similitud semantica entre las razones de la respuesta y las del gold.

    python puntuar_porque_semantico.py --particion desarrollo
    python puntuar_porque_semantico.py --particion desarrollo --carpeta datos/respuestas/pre_kggen

comparar.puntuar_razones solo cuenta una razon si la respuesta la CITA (anclar): una parafrasis
correcta vale 0. Esta medida complementa aquella sin llamar a ningun modelo generativo: lee las
respuestas ya guardadas (<particion>_<condicion>_porque.jsonl) y compara, por coseno de
incrustaciones de oracion (bge-base-en-v1.5, las del RAG), cada razon de la respuesta con las
razones del gold de esa pregunta. Emparejamiento voraz al estilo de BERTScore, sin umbral:
  R blanda  media, sobre las razones del gold, del mayor coseno con una razon de la respuesta;
  P blanda  media, sobre las razones de la respuesta, del mayor coseno con una razon del gold;
  azar      lo mismo que R, pero contra las razones del gold de OTRAS preguntas (linea de referencia).
Una respuesta sin razones puntua 0. El coseno mide si hablan de lo mismo, no si dicen lo mismo:
una negacion apenas lo baja (ver --demo y OBS-4), asi que se reporta junto a la medida por cita.
"""
from __future__ import annotations

import argparse
import json
import statistics as st
from pathlib import Path

import numpy as np

from comparar import CONTEXTO, _limpia
from comun import DATOS
from rag import _emb


def razones(ans):
    rs = ans.get("reasons", []) if isinstance(ans, dict) else []
    return [x for x in (_limpia(r) for r in ([rs] if isinstance(rs, str) else rs or [])) if x]


def vec(textos):
    return _emb().encode(list(textos), normalize_embeddings=True)


def blanda(resp, gold):
    """(P, R) blandas entre dos listas de frases; (0, 0) si la respuesta no da razones."""
    if not resp or not gold:
        return 0.0, 0.0
    sim = vec(resp) @ vec(gold).T
    return float(sim.max(axis=1).mean()), float(sim.max(axis=0).mean())


def demo():
    gold = ["MongoDB does not support joins."]
    for nombre, r in (("cita literal", "MongoDB does not support joins."),
                      ("parafrasis", "Joins are unavailable in MongoDB."),
                      ("negacion invertida", "MongoDB does support joins."),
                      ("otro asunto del mismo ADR", "PostgreSQL has a larger community."),
                      ("otro tema", "The team prefers tabs over spaces.")):
        print(f"  {nombre:<28} coseno = {blanda([r], gold)[1]:.3f}   «{r}»")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="desarrollo")
    ap.add_argument("--carpeta", default=str(DATOS / "respuestas"))
    ap.add_argument("--demo", action="store_true", help="cita, parafrasis y negacion frente a una razon de juguete")
    a = ap.parse_args()
    if a.demo:
        return demo()
    qs = {q["id"]: q for q in map(json.loads, open(DATOS / "consultas_porque.jsonl", encoding="utf-8"))}
    print("| Condicion | n | con razones | P blanda | R blanda | azar | elegida correcta | razones citadas (anclar) |")
    print("|---|---|---|---|---|---|---|---|")
    for cond in CONTEXTO:
        f = Path(a.carpeta) / f"{a.particion}_{cond}_porque.jsonl"
        if not f.exists():
            continue
        rs = list({r["id"]: r for r in map(json.loads, open(f, encoding="utf-8")) if r["id"] in qs}.values())
        P, R, azar = [], [], []
        for r in rs:
            resp = razones(r["respuesta"])
            gold = [_limpia(g) for g in qs[r["id"]]["razones"]]
            p, rc = blanda(resp, gold)
            P.append(p)
            R.append(rc)
            otras = [_limpia(g) for i, q in qs.items() if i != r["id"] for g in q["razones"]]
            if resp:
                azar.append(float((vec(otras) @ vec(resp).T).max(axis=1).mean()))
        print(f"| {cond} | {len(rs)} | {sum(bool(razones(r['respuesta'])) for r in rs)} | {st.mean(P):.2f} | {st.mean(R):.2f} "
              f"| {st.mean(azar) if azar else 0:.2f} | {sum(r['acierto'] for r in rs)}/{len(rs)} "
              + (f"| {st.mean(r['razones_cubiertas'] for r in rs):.2f} |" if all('razones_cubiertas' in r for r in rs) else '| – |'))


if __name__ == "__main__":
    main()
