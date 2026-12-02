# Grafos de conocimiento frente a RAG para la trazabilidad de decisiones de arquitectura

Código y datos del trabajo de fin de carrera *Construcción multiagente de grafos de conocimiento dinámicos para la trazabilidad auditable de decisiones de ingeniería de software: un estudio comparativo frente a recuperación aumentada por generación con modelos de lenguaje pequeños* (Andrés Vega, Ingeniería en Ciencias de la Computación, USFQ, 2026).

**La pregunta.** Los registros de decisiones de arquitectura (ADR) se reemplazan unos a otros, así que saber qué se decidió, por qué y si sigue vigente obliga a leer varios documentos. ¿Responde mejor un grafo de conocimiento que hace explícita esa trazabilidad o un RAG sobre el texto, si ambos usan el mismo modelo pequeño ejecutado en local?

**Cómo se responde.**

1. Se define el esquema del grafo a partir de 17 preguntas de competencia.
2. Se arma un corpus de 140 ADR de 25 repositorios públicos y se anotan 45 a mano como referencia.
3. Un pipeline multiagente (LangGraph + Qwen3-4B) extrae el grafo de cada ADR, ancla cada evidencia al texto y lo valida contra el esquema.
4. El grafo y un RAG vectorial responden las mismas 172 preguntas de prueba con el mismo modelo y el mismo presupuesto de contexto (2048 tokens).

**Resultado principal (partición de prueba, 172 preguntas):**

| Condición | Aciertos |
|---|---|
| RAG sobre el texto | 126 |
| Grafo, recuperación al estilo Zep (`zep`) | 126 |
| Grafo, `zep_v2` (la ficha declara lo que el ADR no contiene) | 135 |
| Grafo, `zep_v3` (ablación: subgrafo de los ADR nombrados) | 138 |

El grafo acierta más en reemplazos y vigencia; el RAG, en las razones de cada decisión. El análisis completo está en el documento de la tesis.

---

## Estructura

```
Extraccion_ADR/                 1. Corpus
├── adr_harvester.py, adr_repo_harvester.py, discover_old_repos.py   recolección desde GitHub
├── build_corpus.py, select_tesis_subset.py                          selección de los 140 ADR
└── corpus_tesis/
    ├── corpus_manifest.csv         los 140 ADR (repositorio y ruta)
    ├── fechas_git.csv / .py        commit fijado, fecha de registro y licencia de cada ADR
    ├── ground_truth_reemplazos.csv cadenas de reemplazo declaradas
    ├── evidencia_temporal.csv / .py  regla temporal (E1/E2) de cada par de reemplazo
    ├── particion.csv / .py         partición desarrollo / prueba por repositorio
    ├── gold_congelado.json         huellas del gold, fijadas antes de evaluar
    ├── descargar_adr.py            reconstruye los textos de los ADR (ver abajo)
    └── anotacion/                  2. Referencia anotada a mano (gold)
        ├── anotaciones.csv         45 ADR anotados
        ├── gold_anotado.json       el gold como grafo
        ├── csv_a_grafo.py          conversor y validador
        ├── guia_anotacion.md, criterios_anotacion*.md   guía de anotación (v1)
        ├── codebook.md             codebook de categorías (v1.2), lo leen el pipeline y Gemini
        └── anotador/               herramienta local de anotación

Ontologia/                      3. Esquema del grafo
├── cqbycq/                     implementación de CQbyCQ (Saeedizade y Blomqvist, 2024) con Gemini
├── inputs/                     historias de usuario y preguntas de competencia
├── prompts/                    prompts del método
├── tests/                      pruebas sin llamadas a la API
└── outputs/
    ├── esquema_plan/, esquema_madr/   corridas de CQbyCQ de las que salen los esquemas
    └── esquema_v1/, esquema_v1_1/     esquemas congelados, validador (conformidad.py) y consultas

Anotador_LLM/                   4. Segundo anotador independiente (Gemini) y acuerdo con el gold
├── anotar_gemini.py, acuerdo.py
├── segundo_anotador/           con la guía v1
└── segundo_anotador_codebook/  con el codebook

Prototipo/                      5. Construcción, recuperación y evaluación
├── ejecutar.py                 lanzador de todos los scripts (ver «Reproducir»)
├── comun.py                    rutas, modelo y parámetros compartidos
├── construccion/               pipeline multiagente y asignación de tema
├── recuperacion/               RAG y las tres versiones de la recuperación sobre el grafo
├── evaluacion/                 preguntas, comparación y los bloques de evaluación
├── analisis/                   análisis complementarios (fechas excluidas, costos, sensibilidad)
├── ablaciones/                 el mismo pipeline con Gemma 4 y la extracción por entidad
├── herramientas/               demostración de una pregunta y visor del grafo de un ADR
└── congelados/                 configuraciones fijadas antes de cada corrida de prueba
```

## Los textos de los ADR no están en el repositorio

41 de los 140 ADR vienen de repositorios sin licencia, y que un repositorio sea público no autoriza a redistribuirlo. Se publican los identificadores (repositorio, ruta y commit en `fechas_git.csv`), las anotaciones y el procedimiento para reconstruir el corpus:

```
cd Extraccion_ADR/corpus_tesis
python descargar_adr.py        # crea adr/ con los 140 ADR en la versión anotada
```

Cada fichero se descarga en el commit en que coincide con la copia anotada, no en el `HEAD` actual, porque tres ADR se editaron en GitHub después de la recolección.

## Requisitos

- Python 3.13 y las dependencias de `Prototipo/requirements.txt` (y `Ontologia/requirements.txt` para CQbyCQ).
- [Ollama](https://ollama.com) con `qwen3:4b-instruct`. `gemma4:26b` solo hace falta para la ablación de modelo.
- La variable `GEMINI_API_KEY`, solo para el segundo anotador y para CQbyCQ.
- Los experimentos se corrieron en una GPU de 16 GB (RTX 3080 Ti).

## Reproducir

Todos los scripts del prototipo se ejecutan con el lanzador, desde cualquier carpeta:

```
python Prototipo/ejecutar.py                       # lista los scripts con su descripción
python Prototipo/ejecutar.py <script> [argumentos]
```

Los scripts se importan entre sí por su nombre (`import comparar`). El lanzador pone las subcarpetas en la ruta de Python, así que los ficheros siguen idénticos a los que produjeron los resultados. Las salidas van a `Prototipo/datos/` y `Prototipo/registros/`, que no se publican porque se regeneran.

**1. Corpus y gold**

```
cd Extraccion_ADR/corpus_tesis && python descargar_adr.py
cd anotacion && python csv_a_grafo.py
cd ../../..
```

**2. Índice del RAG, grafo y temas**

```
python Prototipo/ejecutar.py rag indexar
python Prototipo/ejecutar.py pipeline --particion prueba        # construye un grafo por ADR
python Prototipo/ejecutar.py asignar_tema --particion prueba
```

`construccion/pipeline.py` es la versión v1.3: codebook en la extracción, sin codebook en las relaciones. Sus resultados se reportan con `--sufijo codebook_v13`. El grafo titular de la comparación se construyó con la v1, que está en el commit `0fd84e3`:

```
git show 0fd84e3:Prototipo/pipeline.py > Prototipo/construccion/pipeline_v1.py    # en Git Bash, Linux o macOS
python Prototipo/ejecutar.py pipeline_v1 --particion prueba
```

En PowerShell, `>` guarda el fichero en UTF-16; para evitarlo, ejecuta la primera línea en Git Bash.

**3. Preguntas y comparación (bloques 2 y 3)**

```
python Prototipo/ejecutar.py respuestas_esperadas               # preguntas del protocolo y respuestas esperadas
python Prototipo/ejecutar.py comparar --particion prueba --condicion rag
python Prototipo/ejecutar.py comparar --particion prueba --condicion zep
python Prototipo/ejecutar.py recuperar_zep_v2 --particion prueba
python Prototipo/ejecutar.py recuperar_zep_v3 --particion prueba
python Prototipo/ejecutar.py comparar --particion prueba --resumen
```

**4. Resto de la evaluación**

| Qué | Comando |
|---|---|
| Bloque 1: grafo frente al gold | `evaluar_b1 --particion prueba` (v1.3: `--variante _codebook_v13`) |
| Bloque 1 con todas las categorías | `evaluar_b1_completo --particion prueba` |
| Preguntas de juicio | `preguntas_juicio --generar`, luego `preguntas_juicio --particion prueba` |
| Preguntas de porqué | `variantes_porque --generar`, luego `variantes_porque --particion prueba` |
| Bloque 4: reproducibilidad | `bloque4 --particion prueba --condicion zep` |
| Ablación con Gemma 4 | `pipeline_otro_modelo gemma4:26b codebook_v13_gemma4-26b_voz prueba` |
| Ver una pregunta paso a paso | `demo_pregunta --id CQ5-012` |

**5. Segundo anotador y esquema**

```
cd Anotador_LLM
python anotar_gemini.py                         # con el codebook (--sin-codebook reproduce la guía v1)
python acuerdo.py --codebook --particion prueba

cd ../Ontologia
python -m cqbycq run --story inputs/historia_adr_v1_1.json    # 17 preguntas de competencia
python tests/test_offline.py                                  # pruebas sin llamadas a la API
```

**Configuración fija.** Temperatura 0, semilla 42, `num_ctx` 16384 y presupuesto de contexto de 2048 tokens en todas las condiciones (`Prototipo/comun.py`).

## Configuraciones congeladas

Antes de cada corrida en la partición de prueba se fijó la configuración en `Prototipo/congelados/`: parámetros, cifras de desarrollo y la huella sha256 de cada script y fichero de entrada. Las huellas de los scripts coinciden con los ficheros de este repositorio. La excepción es `pipeline.py` en `zep_congelado.json`, que corresponde a la v1 del commit `0fd84e3`. Las rutas que aparecen dentro de esos JSON son relativas a `Prototipo/` y anteriores a la organización en subcarpetas.

## Uso de inteligencia artificial

El código de este repositorio se escribió con la asistencia de Claude Code (Anthropic), un asistente de programación basado en un modelo de lenguaje. El diseño del estudio, las decisiones de método, la anotación manual de los 45 ADR de referencia y la interpretación de los resultados son del autor.

Aparte de eso, el sistema estudiado usa modelos de lenguaje como componentes:

- Qwen3-4B construye el grafo y responde las preguntas.
- Gemma 4 26B se usa en la ablación de modelo.
- Gemini actúa como segundo anotador y genera el esquema con CQbyCQ.
