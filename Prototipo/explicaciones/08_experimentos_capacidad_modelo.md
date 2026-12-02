# ¿Falla la estructura o falla el modelo? Experimentos sobre la construcción del grafo

Andrés Vega · 25 de noviembre de 2026

**En pocas palabras.** El grafo construido con Qwen3-4B pierde o confunde sobre todo las categorías que exigen juicio (justificación, problema, información adicional), y en la respuesta no sabe abstenerse cuando el dato no existe. Probé a cambiar la especificación (codebook), el prompt, el orden de las llamadas y el contexto que recibe el modelo: los errores **cambian de forma**, pero no desaparecen. Cuando dejo todo igual y **cambio solo el modelo** (Gemma 4 26B), los mismos fallos se corrigen. Por eso concluyo que el límite está en la capacidad de Qwen3-4B y no en la estructura del pipeline.

---

## 1. Cómo leer las cifras: precisión, recall y F1

### 1.1 Qué se compara

Para cada ADR anotado hay dos listas de fragmentos etiquetados:

- el **gold**: lo que anoté a mano (por ejemplo, «este fragmento es una justificación»);
- el **pipeline**: lo que extrajo Qwen.

Un fragmento del pipeline **acierta** si cae sobre el mismo trozo del ADR que un fragmento del gold **y tiene la misma categoría**. «Cae sobre el mismo trozo» significa que los dos fragmentos se solapan en al menos el 50 % del más corto (`evaluar_b1.py:43`, el mismo criterio que `acuerdo.py`). Ejemplo, ejecutado con la función real `_solapa`:

> Texto del ADR: «We chose PostgreSQL because it supports JSONB. It is also free and the team knows it well.»

| Gold | Pipeline | ¿Se emparejan? | Por qué |
|---|---|---|---|
| «because it supports JSONB» | «We chose PostgreSQL because it supports JSONB.» | ✅ sí | el gold entero está dentro del fragmento del pipeline |
| «because it supports JSONB» | «We chose PostgreSQL» | 🗑 no | no comparten ni un carácter |
| «It is also free and the team knows it well.» | «the team knows it well» | ✅ sí | el fragmento corto está entero dentro del largo |

Cada fragmento del gold se empareja con un solo fragmento del pipeline y viceversa.

### 1.2 Las tres medidas

Para una categoría (por ejemplo, justificación):

| Medida | Fórmula | Pregunta que responde | Baja cuando el modelo… |
|---|---|---|---|
| **Precisión (P)** | aciertos ÷ lo que **marcó** el pipeline | «De lo que el modelo dijo que era una justificación, ¿cuánto lo era?» | **inventa** o etiqueta mal (falsos positivos) |
| **Recall o exhaustividad (R)** | aciertos ÷ lo que **hay** en el gold | «De las justificaciones que había, ¿cuántas encontró?» | **omite** (falsos negativos) |
| **F1** | 2·P·R ÷ (P + R) | Un solo número que resume las dos | cualquiera de las dos es baja |

La F1 es una media **armónica**: no deja que una medida alta tape a una baja. Con P = 1,00 y R = 0,20, la media normal daría 0,60, pero la F1 da 0,33.

### 1.3 Para explicárselo a un niño: la búsqueda de huevos de Pascua

En el jardín hay **5 huevos escondidos** (el gold). Cada niño vuelve con una canasta (lo que marcó el pipeline). Hay huevos de verdad (aciertos) y piedras que el niño creyó que eran huevos (errores).

- **Precisión:** de lo que hay en tu canasta, ¿cuánto son huevos de verdad?
- **Recall:** de los 5 huevos del jardín, ¿cuántos trajiste?
- **F1:** la nota final, que solo es alta si traes muchos huevos **y** pocas piedras.

| Niño | Canasta | Huevos de verdad | P | R | F1 | Cómo es |
|---|---|---|---|---|---|---|
| El callado | 1 cosa | 1 | **1,00** | 0,20 | 0,33 | Solo trae lo que está seguro: nunca se equivoca, pero se deja casi todo |
| El hablador | 10 cosas | 4 | 0,40 | **0,80** | 0,53 | Recoge todo lo que se parece a un huevo: encuentra casi todos, pero trae 6 piedras |
| El equilibrado | 5 cosas | 4 | 0,80 | 0,80 | **0,80** | Encuentra casi todos y trae poca basura |
| El que no busca | 0 cosas | 0 | 0,00 | 0,00 | 0,00 | No trae nada |
| El que solo trae piedras | 6 cosas | 0 | 0,00 | 0,00 | 0,00 | Trae mucho, pero nada sirve |

(Cifras calculadas con la función real `prf` de `evaluar_b1.py:66`.)

**Cómo se traduce a mi tesis:**

| En el juego | En el pipeline |
|---|---|
| Huevos escondidos | Fragmentos de una categoría en el gold (p. ej., las 20 justificaciones de desarrollo) |
| Canasta | Fragmentos que Qwen marcó con esa categoría |
| Huevo de verdad | Fragmento que se solapa ≥ 50 % con uno del gold **y** con la misma categoría |
| Piedra | Fragmento inventado, o real pero con la categoría equivocada |
| Huevo que se quedó en el jardín | Elemento del gold que Qwen no extrajo, o que extrajo con otra etiqueta |

Un matiz importante: si Qwen encuentra la frase exacta pero le pone **otra etiqueta** (una justificación marcada como argumento), cuenta **doble en contra**. Es una piedra en la canasta de «argumento» y un huevo que falta en la de «justificación».

### 1.4 Qué significan valores altos o bajos en mi caso

| Patrón | Qué está haciendo Qwen | Ejemplo real (desarrollo) |
|---|---|---|
| P alta, R baja | Es «el callado»: lo que extrae está bien, pero omite mucho | Justificación en v1.3: marcó 4, 3 bien, de 20 en el gold → **P 0,75, R 0,15, F1 0,25** |
| P baja, R alta | Es «el hablador»: encuentra casi todo, pero inventa o etiqueta de más | Información adicional con una llamada por entidad: marcó 40, 10 bien, de 14 → **P 0,25, R 0,71** |
| P y R altas | Extrae bien | Decisión: 10 de 10 → **P = R = F1 = 1,00** |
| P y R en 0 con muchas predicciones | Es «el que solo trae piedras» | Argumento con una llamada por entidad: marcó 18, ninguno coincide con los 6 del gold → **F1 0,00** |

Para el grafo, una **precisión baja** es la más peligrosa: mete afirmaciones falsas que luego el modelo de respuesta cita como si fueran ciertas (el caso CQ2-153 de la sección 3.6). Un **recall bajo** produce respuestas incompletas o «none» cuando sí había respuesta (las preguntas de porqué).

---

## 2. El punto de partida: los dos fallos que señaló el tutor

1. **Fallo 1, en la construcción del grafo:** justificación y problema salen mezclados con otras categorías o no salen. En prueba, la v1 recuperó solo 4 de las 48 justificaciones del gold (F1 0,15).
2. **Fallo 2, en la respuesta:** cuando la respuesta correcta es «none», la recuperación al estilo Zep llena el contexto con hechos de ADR vecinos y Qwen responde con datos del vecino (CQ2-139, Traefik).

La pregunta de fondo es si estos fallos son de mi diseño (esquema, codebook, prompts, recuperación) o del modelo.

---

## 3. Los experimentos, en orden

Todos se diseñaron y midieron primero en **desarrollo** (24 ADR, 10 anotados). Solo los marcados como «prueba» se corrieron en la partición de prueba (116 ADR, 35 anotados).

### 3.1 ¿La especificación era mala? → Codebook v1.2

**Qué cambié.** Escribí un codebook al estilo de Halterman y Keith: definición, unidad, qué incluye, qué excluye y ejemplos positivos y negativos de cada categoría. Lo recibieron sin cambios los tres anotadores: el gold (yo), Gemini y Qwen.

**Resultado.**

| | Gemini (acuerdo con el gold) | Qwen (F1 en desarrollo) |
|---|---|---|
| Problema | 0,22 → **0,64** | 0,43 → 0,36 |
| Participante | 0,35 → **1,00** | — |
| Información adicional | 0,23 → **0,44** | 0,00 → 0,00 |
| Justificación | — | 0,26 → 0,25 |

**Qué descarta.** Con el mismo texto, un modelo grande mejora mucho y Qwen no. Esto no prueba todavía que el problema sea el modelo, pero sí que la especificación se entiende cuando el lector es capaz de seguirla.

### 3.2 ¿Qwen no encuentra las frases o no sabe clasificarlas? → Diagnóstico error por error

**Qué hice.** Revisé uno por uno los 26 elementos del gold de desarrollo en las dos categorías problemáticas (20 justificaciones y 6 problemas).

| Resultado | Elementos | Ejemplo |
|---|---|---|
| ✅ Bien (frase y etiqueta) | 5 | DFE 0001-web-framework |
| ⏸ Frase exacta, **otra etiqueta** | 15 | DFE 0006: 4 justificaciones como argumento; react-router 0016: 6 justificaciones bajo «Rationale» como driver |
| 🗑 No extraídos | 6 | grafana 0002-logs: Qwen escribió solo 32 tokens en toda la extracción |

**Qué descarta.** El anclaje y la segmentación funcionan: Qwen copia bien la frase. El error dominante es de **clasificación**, que es justo lo que exige juicio.

**Lo que descartamos por overfitting.** Validar con reglas de sección («lo que está bajo Rationale es justificación») o dar la sección en la entrada habría subido las cifras. Lo descarté porque son delimitadores escritos para cada etiqueta, y esa es precisamente la tarea que debería hacer el modelo. Por la misma razón descarté el etiquetado por frase, que solo corregía problema y justificación.

### 3.3 Más instrucciones pueden empeorar a un modelo pequeño → Codebook en el paso de relaciones

**Qué observé.** Con el codebook también en la llamada de relaciones (que el codebook no cubre), Qwen invirtió la dirección de «DFE 0006 superseded by 0011»: 4 de 5 relaciones bien, frente a 5 de 5 sin codebook. Aislado con las mismas entidades, la única diferencia era el mensaje de sistema.

**Qué cambié (v1.3).** El codebook solo entra en las llamadas que deciden categorías y la de relaciones vuelve al sistema de la v1: relación 0,80 → 1,00.

**Qué indica.** Instrucciones irrelevantes para la tarea distraen a Qwen. Es la primera señal de que su capacidad para manejar contexto largo es limitada.

### 3.4 El experimento clave: cambiar solo el modelo → Ablación con Gemma 4 26B

**Qué cambié.** Nada del pipeline: el mismo esquema, el mismo codebook, el mismo anclaje, el mismo validador y el mismo evaluador. Solo el modelo: Gemma 4 26B (MoE, 8 de 128 expertos activos, cuantizado Q4_K_M, local en Ollama). Única adaptación: Gemma hace una llamada a función por respuesta, así que se le pide la siguiente hasta que termina (cambio de protocolo de interacción, declarado).

**Bloque 1 en desarrollo (F1):**

| Categoría | Qwen v1 | Qwen codebook | Gemma codebook |
|---|---|---|---|
| Justificación | 0,26 | 0,25 | **0,86** (19 de 20 bien) |
| Problema | 0,43 | 0,36 | **0,73** |
| Información adicional | 0,00 | 0,00 | **0,75** |
| Argumento | 0,60 | 0,63 | 0,80 |
| Consecuencia | 0,83 | 0,74 | 0,48 |
| Relación entre ADR | 1,00 | 1,00 | 0,00 (ver limitaciones) |

**Bloque 1 en prueba (35 ADR anotados):**

| | Qwen v1 | Qwen v1.3 | Gemma v1.3 |
|---|---|---|---|
| Justificaciones bien (de 48) | 4 | 8 | **30** |
| F1 justificación | 0,15 | 0,26 | **0,69** |
| F1 problema | 0,35 | 0,26 | **0,52** |
| Global P / R / F1 | 0,91 / 0,58 / 0,71 | 0,83 / 0,62 / 0,71 | 0,75 / 0,67 / 0,71 |

**Qué muestra.** Con la misma estructura, el modelo mayor resuelve justo las categorías de juicio que Qwen no resuelve. La F1 global es igual porque Gemma tiene sus propios fallos (consecuencia, relaciones). Por eso no digo que «Gemma es mejor en todo», sino que **la estructura permite extraer las categorías difíciles cuando el modelo tiene capacidad**.

### 3.5 Techo de referencia → Gemini con el codebook

Gemini, con el mismo codebook y sin ver el gold, llega en prueba a justificación 0,73, problema 0,67 y F1 global 0,82. No es una comparación directa (otro modelo, otra interfaz), pero marca hasta dónde llega la tarea con un modelo grande.

### 3.6 El fallo 2 también es del modelo → Abstención

**Qué cambié en la estructura (zep_v2).** La ficha del ADR declara explícitamente lo que falta («not stated in the ADR: …») y los hechos se ordenan por su distancia al ADR que nombra la pregunta. En prueba, el protocolo pasó de **126 a 135** aciertos de 172 y CQ2-139 pasó a «none». La estructura sí corrigió parte del fallo.

**Pero en CQ2-153 (desarrollo) Qwen sigue fallando:**

| Contexto que recibe | Respuesta de Qwen | Respuesta de Gemma |
|---|---|---|
| zep_v2: hechos propios primero y la ausencia escrita en la ficha | 🗑 copia las alternativas del ADR vecino 0015 | ✅ «none» |
| zep_v3: **solo** el subgrafo del ADR nombrado, sin vecinos | 🗑 saca alternativas de la frase de decisión | — |

Aun sin distractores, y con la ausencia escrita en el contexto, Qwen no se abstiene.

**Mismo contexto, distinto modelo (prueba):** zep_v2 con Qwen 135, con Gemma **141**. En las preguntas de fechas con abstención (CQ7), Qwen acierta 2 de 9 y Gemma 9 de 9.

### 3.7 Hoy: ¿es solo sobrecarga de contexto? → Una llamada por entidad

**Hipótesis.** La llamada de extracción lleva a la vez el codebook entero, las 12 funciones y el ADR (mediana de 4 682 tokens de entrada, cuando un ADR tiene unos 500). Quizá Qwen falla por exceso de contexto y no por capacidad.

**Qué cambié** (`Prototipo/pipeline_por_entidad.py`; `pipeline.py` sin tocar). Hice 12 llamadas por ADR, una por tipo de entidad, cada una con las reglas generales del codebook, solo la sección de esa categoría y solo esa función (sistema de 350-700 tokens en vez de 2 279). En una segunda variante (`--contraste`) añadí además una línea de definición de cada una de las otras 11 categorías, para que pudiera distinguirlas.

**Resultado en desarrollo (F1):**

| Categoría | Qwen v1.3 (una llamada) | Por entidad | Por entidad + contraste |
|---|---|---|---|
| Justificación | 0,25 | **0,65** | **0,65** |
| Problema | 0,36 | **0,63** | 0,60 |
| Información adicional | 0,13 | 0,37 | 0,44 |
| Argumento | 0,63 | 0,00 | 0,00 |
| Consecuencia | 0,85 | 0,65 | 0,76 |
| Driver | 0,74 | 0,71 | 0,67 |
| Confirmaciones / participantes inventados | 0 / 0 | 3 / 2 | 6 / 6 |
| **Global P / R / F1** | **0,87** / 0,78 / **0,82** | 0,59 / **0,90** / 0,71 | 0,56 / **0,90** / 0,69 |
| Fragmentos con 2 o más etiquetas | 12 | 76 | 88 |

**Qué muestra.**

- La hipótesis se cumple **en parte**: con poco contexto, Qwen deja de omitir. La justificación pasa de 0,25 a 0,65 y encuentra los 6 problemas. Qwen pasa de ser «el callado» a ser «el hablador».
- Pero cuando la única función disponible es `argument`, Qwen la llama aunque el ADR no tenga pros ni contras: marca justificaciones, viñetas de listas e incluso argumentos en ADR sin alternativas. La precisión cae de 0,87 a 0,59 y la F1 global **baja** de 0,82 a 0,71.
- Añadir el contraste no devuelve la precisión (0,56): el exceso no es tanto de doble etiquetado como de **elementos inventados** (29 de información adicional, 15 argumentos y 10 drivers sin pareja en el gold). Saber lo que *no* es un argumento no le basta si siente que tiene que llamar a la función.

Es la misma falta de abstención del fallo 2: Qwen no sabe decir «aquí no hay nada».

---

## 4. Cómo llego a la conclusión de que es el modelo

| Lo que cambié | ¿Se arregló con Qwen? | Qué pasó |
|---|---|---|
| La especificación (codebook) | No | Gemini sí mejoró con el mismo texto |
| El contexto del paso de relaciones (v1.3) | Sí, en relaciones | Quitar instrucciones irrelevantes le ayudó |
| La recuperación (zep_v2, zep_v3) | En parte (126 → 135) | Pero aun con la ausencia escrita y sin vecinos, no se abstiene |
| El tamaño del contexto (una llamada por entidad) | No | Cambia omisiones por invenciones; la F1 global baja |
| **Solo el modelo (Gemma 26B)**, todo lo demás igual | **Sí**, en las categorías de juicio y en la abstención | Justificación 8 → 30 de 48 en prueba; CQ2-153 «none»; 135 → 141 |

El razonamiento es el de una ablación:

1. Cuando cambio la estructura y dejo el modelo, el error **se mueve** (de omitir a inventar, de una etiqueta a otra) pero no desaparece.
2. Cuando dejo la estructura y cambio el modelo, el error **desaparece** en las mismas categorías.
3. Las dos conductas que fallan (clasificar con juicio y abstenerse) son las que la literatura atribuye a la capacidad del modelo. Halterman y Keith (2025, p. 1) observan que los modelos abiertos de 7-12B tienen limitaciones para seguir codebooks sin ejemplos resueltos, y que el ajuste supervisado los mejora. Qwen3-4B es aún más pequeño.
4. Además, en el último experimento la conducta de Qwen se parece a la de los dos extremos del juego de los huevos según cuánto contexto recibe: con mucho omite y con poco inventa. No hay un punto intermedio que resuelva las dos cosas, y eso apunta a capacidad, no a configuración.

**Conclusión:** la estructura (esquema, codebook, anclaje, validador, recuperación) es capaz de producir un grafo correcto. El cuello de botella es que Qwen3-4B no hace de forma fiable las decisiones de juicio ni se abstiene. Esto se declara como limitación del modelo, no del método.

---

## 5. Limitaciones de estos experimentos (para ser honesto)

- **Muestra pequeña en desarrollo:** 10 ADR anotados (20 justificaciones, 6 problemas, 6 argumentos). Las diferencias de desarrollo son indicativas. Las de Gemma se confirmaron en prueba, pero las de «una llamada por entidad» solo se midieron en desarrollo.
- **Gemma no es una comparación perfecta:** necesitó el adaptador multiturno y nunca rellena el argumento `type` de las relaciones entre ADR (relación 0,00). No verifiqué si es culpa del modelo o de la plantilla de Ollama. Es más grande **y** de otra familia, así que no aísla solo el tamaño.
- **Gemini** es otra interfaz y otro modelo: sirve como techo, no como comparación directa.
- **No determinismo:** Ollama en GPU no es determinista del todo (las alternativas de grafana 0002-logs aparecen o no al repetir la llamada) y no hice test-retest.
- **El gold lo anoté yo**, sin un segundo anotador humano. La sensibilidad con Gemini como referencia no cambió el orden de las condiciones.

---

### Dónde están los datos

| Experimento | Script | Resultados |
|---|---|---|
| Codebook y v1.3 | `Prototipo/pipeline.py` | `datos/grafos/desarrollo_codebook_v13`, `registros/b1_prueba_codebook_v13_2026-11-22.txt` |
| Gemma | scripts de ablación (sesión del 22-11) | `datos/grafos/*_gemma4-26b*`, `datos/respuestas/desarrollo_zep_v2_*.jsonl` |
| zep_v2 / zep_v3 | `Prototipo/recuperar_zep_v2.py`, `recuperar_zep_v3.py` | `zep_v2_congelado.json`, `v13_zep_v3_congelado.json` |
| Una llamada por entidad | `Prototipo/pipeline_por_entidad.py` (`--contraste`) | `registros/b1_completo_desarrollo_por_entidad{,_contraste}.md` |
