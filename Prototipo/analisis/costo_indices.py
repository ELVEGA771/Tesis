"""OBS-6 del tutor: costo de indexar cada representacion (sin modelo generativo).

    python costo_indices.py --particion prueba > registros/costo_indices_prueba.txt

Mide, en el mismo equipo y con el modelo de embeddings ya cargado:
  RAG    fragmentar los ADR de la particion y calcular sus embeddings (lo que hace rag.indexar);
  grafo  unir los grafos del pipeline, escribir hechos y entidades y calcular sus embeddings y los
         indices BM25 (recuperar_zep.indice).
No escribe en datos/chroma ni modifica ningun indice: todo se calcula en memoria.
"""
from __future__ import annotations

import argparse
import time

import rag
import recuperar_zep
from comun import adr_id, manifiesto, particion


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--particion", default="prueba")
    part = ap.parse_args().particion

    t0 = time.perf_counter()
    rag._emb().encode(["warm-up"], normalize_embeddings=True)
    print(f"carga del modelo de embeddings: {time.perf_counter() - t0:.1f} s (no se cuenta en ninguna condicion)")

    p = particion()
    adrs = [r for r in manifiesto() if p[adr_id(r["repo"], r["filename"])] == part]
    t0 = time.perf_counter()
    frags = [f for r in adrs for f in rag.fragmentar(r["repo"], r["filename"])]
    t1 = time.perf_counter()
    rag._emb().encode([f["texto"] for f in frags], normalize_embeddings=True, batch_size=32)
    t2 = time.perf_counter()
    print(f"RAG   · {part}: {len(adrs)} ADR, {len(frags)} fragmentos; fragmentar {t1 - t0:.1f} s, embeddings {t2 - t1:.1f} s, "
          f"total {t2 - t0:.1f} s")

    t0 = time.perf_counter()
    ix = recuperar_zep.indice(part)
    t1 = time.perf_counter()
    print(f"grafo · {part}: {len(ix['hechos'])} hechos y {len(ix['entidades'])} entidades "
          f"({ix['G'].number_of_nodes()} nodos); unir, escribir, embeddings y BM25 {t1 - t0:.1f} s")


if __name__ == "__main__":
    main()
