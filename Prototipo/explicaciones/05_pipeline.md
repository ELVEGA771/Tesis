# `Prototipo/pipeline.py` — pipeline de construcción del grafo (A5 + A6)

**Qué es en la tesis.** El sistema propuesto, etapa de construcción. Es un pipeline **secuencial determinista** en LangGraph, no un orquestador dinámico, sobre Qwen3-4B-Instruct, que escribe mediante **llamadas a funciones con esquema fijo**. Desde el 2026-10-25 sigue la estructura de **KGGen** (Mo et al., 2025, §4.1): primero se extraen las **entidades** a partir del texto y después las **relaciones** a partir del texto y de la lista de entidades. Entre los dos pasos, el código **ancla** cada entidad al texto del ADR, como el Grounder de ODKE+. Al final, un validador decide si hay que **corregir** (reintento acotado a 3, patrón Reflexion).

**Diferencia con la planificación.** La planificación (§5, fase 3) describe 4 nodos: extracción de evidencia y alternativas, identificación de la decisión y sus relaciones, escritura y validación. El pipeline tiene 6 nodos LangGraph:
- Los dos primeros pasos siguen a KGGen al pie de la letra. La planificación ya los llamaba «análogos» a KGGen.
- El anclaje y la corrección son nodos propios.

Se eligió así porque cada pieza tiene respaldo directo en un paper:

| Pieza | Paper |
|---|---|
| Entidades y luego relaciones | KGGen |
| Anclaje | ODKE+ (Grounder) |
| Corrección con retroalimentación | Reflexion |
| Descomposición en roles | KARMA y MetaGPT |

**Uso:**
```
python pipeline.py --particion desarrollo              # todos los ADR de desarrollo
python pipeline.py --particion desarrollo --limite 3   # solo los 3 primeros
python pipeline.py --adr "repo/x|0011-contentful.md"   # uno solo
python pipeline.py --inspeccionar "repo/x|0011-contentful.md"   # qué dejó cada nodo
```

---

## 0. Conceptos de LangGraph que necesitas

LangGraph modela un programa como un **grafo de estados**:

- **Estado.** Un diccionario que viaja de nodo en nodo. Aquí es la clase `Estado`: repo, texto del ADR, entidades, relaciones, filas, errores, intentos…
- **Nodo.** Una función Python que **recibe el estado completo** y **devuelve solo las claves que cambia**. LangGraph mezcla ese diccionario parcial con el estado, y cada clave devuelta **reemplaza** a la anterior. Por eso `nodo_validar` construye el historial como `historial_viejo + [entrada]` y devuelve la lista entera.
- **Arista.** Dice qué nodo va después. `add_edge(a, b)` es fija; `add_conditional_edges` llama a una función que decide el siguiente nodo según el estado.
- **`END`.** Nodo especial que termina la ejecución.
- **`compile()`.** Valida el grafo y devuelve un objeto ejecutable con `.invoke(estado_inicial, config)`.
- **Checkpointer.** Si se pasa a `compile()`, guarda el estado después de cada nodo (sección 15).

Una restricción de LangGraph: **un nodo no puede llamarse igual que una clave del estado**. Por eso los nodos se llaman `extraer_entidades` y `extraer_relaciones`, y las claves `entidades` y `relaciones`.

El flujo (Figura 4.1):

```
extraer_entidades ─► anclar ─► extraer_relaciones ─► escribir ─► validar ─┬─► END  (todo bien, o 3 intentos)
                       ▲                                                   │
                       └──────────── corregir ◄── pendientes o errores ────┘
```

### Ejemplo que se usa en todo el documento

Un ADR dice: *«Considered options: PostgreSQL, MySQL. PostgreSQL is mature. We will use PostgreSQL. Status: Accepted.»*

1. **extraer_entidades.** Qwen registra:
   - `alternative` PostgreSQL y `alternative` MySQL
   - `argument` «PostgreSQL is mature» (positivo)
   - `decision` «We will use PostgreSQL»
   - `status` «Accepted»

   Cada una lleva su frase copiada del texto.
2. **anclar.** Comprueba que cada frase está en el ADR y les pone nombre: `alt1`, `alt2`, `arg1`, `dec1`, `sta1`.
3. **extraer_relaciones.** Qwen, mirando esa lista, dice:
   - `dec1` elige `alt1`
   - `arg1` es de `alt1`
   - `sta1` = accepted
4. **escribir.** Lo pasa a las filas de la hoja y construye el grafo.
5. **validar.** Lo revisa. Si algo está mal, **corregir** lo arregla por id. Por ejemplo, «reemplaza `dec1`» o «borra `dec2`».

---

## 1. Docstring e importaciones (líneas 1–74)

El docstring resume los 6 nodos, la cita de KGGen, el idioma de los prompts (inglés), las salidas y el checkpointing. Importaciones relevantes:

```python
import copy
...
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph

from comun import CORPUS, DATOS, TESIS, chat, manifiesto, particion, texto_adr

sys.path.insert(0, str(CORPUS / "anotacion"))
from csv_a_grafo import COLUMNAS, SIMPLES, adr_id as nodo_adr, construir  # noqa: E402
from conformidad import VOCABULARIO, comprobar  # noqa: E402
```

- `copy`: para copiar una función de entidad y añadirle el parámetro `replaces` en corregir, sin tocar la original.
- `SqliteSaver`: el checkpointer (sección 15).
- `csv_a_grafo.py` y `conformidad.py` viven en otras carpetas. `sys.path.insert` las hace importables. Al importarse, `csv_a_grafo` añade a su vez la carpeta del esquema v1.1.
- Qué se importa y por qué:

  | Nombre | Qué es |
  |---|---|
  | `COLUMNAS` | Las 15 columnas de la hoja de anotación |
  | `SIMPLES` | Los elementos «simples» (decisión, contexto…) y su nombre de nodo; sirve para saber qué nodo del grafo corresponde a cada entidad (sección 11.3) |
  | `adr_id as nodo_adr` | Id de nodo de un ADR (`adr_<repo>__<fichero>`) |
  | `construir` | Filas → grafo; **la misma función que genera el gold** |
  | `VOCABULARIO`, `comprobar` | Vocabularios cerrados del esquema y el validador de A6 |

- `TESIS` se importa pero **no se usa**: se puede borrar.

## 2. Constantes y vocabularios (líneas 77–86)

```python
MAX_INTENTOS = 3
UMBRAL_ANCLA = 0.85
ESTADOS = sorted(s.removeprefix("status_") for s in VOCABULARIO["NormalizedStatus"])
TIPOS_REL = sorted(s.removeprefix("reltype_") for s in VOCABULARIO["RelationType"])
POLARIDAD = {"positive": "positiva", "negative": "negativa", "neutral": "neutra"}
ROLES = ["decision-maker", "consulted", "informed"]
SENTIDO = ["this_is_source", "this_is_target"]
```

- `MAX_INTENTOS = 3` significa 1 extracción + 2 correcciones.
- `UMBRAL_ANCLA` fue calibrado con `calibrar_ancla.py` (explicación 08).
- Los estados (6) y los tipos de relación (3) **salen del esquema congelado**, no se escriben a mano. Si el esquema cambiara, las funciones de Qwen cambiarían solas.
- `POLARIDAD`: Qwen ve los valores en inglés y la hoja los guarda en español.

## 3. Cómo se construyen las funciones para Qwen (líneas 89–101)

```python
def _f(funcion, descripcion, **props):      # entidad: siempre con "evidence"
def _r(funcion, descripcion, **props):      # relación entre entidades: sin evidencia, los extremos son ids
S = lambda d, enum=None: {...}              # un parámetro de texto, con enum opcional
```

Cada función es un JSON Schema en el formato de *tools* de Ollama.
- **`_f`**: toda entidad exige `evidence`, el fragmento copiado del ADR.
- **`_r`**: una relación entre entidades no lleva evidencia propia; sus extremos son **ids** de entidades ya ancladas, y la evidencia ya está en ellas.
- **`S(..., enum)`**: restringe el valor a una lista, por ejemplo los ids de las alternativas.

## 4. Las funciones del paso 1, entidades (líneas 103–131)

`HERRAMIENTAS_ENTIDADES` ofrece 12 funciones:

| Función | Parámetros (además de `evidence`) | Elemento de la hoja |
|---|---|---|
| `context` | — | contexto |
| `problem` | — | problema |
| `decision_driver` | — | driver |
| `alternative` | `name` | alternativa |
| `argument` | `polarity` | argumento |
| `consequence` | `polarity` | consecuencia |
| `justification` | — | justificación |
| `confirmation` | — | confirmación |
| `participant` | `name`, `role` | participante |
| `additional_information` | — | info_adicional |
| `decision` | `summary` | decisión |
| `status` | `literal` | estado |

**Ninguna enlaza con otra entidad.** `argument` ya no dice a qué alternativa pertenece, `decision` no dice cuál eligió y `status` no trae su valor normalizado. Todo eso es una **relación** y va al paso 2, como en KGGen.

Junto a la tabla hay tres constantes:
- `UNICAS = {"decision", "status"}`: a lo sumo una por ADR (propiedades funcionales del esquema). Se usa en el reintento (sección 9).
- `PREFIJO`: prefijo del id de cada tipo (`alt`, `arg`, `dec`, `sta`, `rel`…).
- `ENLACES`: para cada relación de enlace, cuál es su sujeto y cuál su objeto. Por ejemplo, `argument_of` tiene como sujeto un `argument` y como objeto una `alternative`.

## 5. Las funciones del paso 2, relaciones (líneas 139–175)

`herramientas_relaciones(entidades, otros, sujetos, con_adr, reemplazo)` arma **solo las funciones cuyos extremos existen**:

| Función | Parámetros | Se ofrece si… |
|---|---|---|
| `chosen_alternative` | `decision` ∈ ids de decisión, `alternative` ∈ ids de alternativa | hay decisión y alternativas |
| `argument_of` | `argument` ∈ ids de argumento, `alternative` ∈ ids de alternativa | hay argumentos y alternativas |
| `normalized_status` | `status` ∈ ids de estado, `normalized` ∈ 6 estados | hay un estado |
| `adr_relation` | `evidence`, `type`, `direction`, `other_adr` ∈ otros ADR del repositorio | el repositorio tiene otros ADR |

- Los `enum` contienen **los ids reales** de ese ADR. En el ejemplo, `alternative` solo puede valer `alt1` o `alt2`. Es la versión en esquema de la instrucción de KGGen: *«Subject and object must be from entities list»*.
- `sujetos` limita qué entidades se pueden enlazar. En un reintento solo se enlazan las nuevas.
- `adr_relation` **sí lleva evidencia** (la frase «Superseded by ADR-0011»), y esa evidencia también se ancla.
- `_reemplaza(herramienta, ids)` añade el parámetro opcional `replaces`; solo se usa en corregir (sección 10).

## 6. Mensaje de sistema y mapeo a la hoja (líneas 178–187)

`SISTEMA` le dice a Qwen tres cosas: que es un extractor de ADR, que registra cada elemento llamando a su función con evidencia literal, y que no llame a la función de un elemento que no está. `ELEMENTO` traduce el nombre de la función al de la columna de la hoja (`argument` → `argumento`), y `FUNCION` hace lo inverso.

## 7. El estado (líneas 190–209)

| Clave | Quién la escribe | Qué es |
|---|---|---|
| `repo`, `archivo`, `texto`, `otros`, `registro` | estado inicial | El ADR, los otros ADR de su repositorio y el nombre del registro de llamadas |
| `crudas` | extraer_entidades, corregir | Llamadas de Qwen **antes** de anclar |
| `crudas_relaciones` | extraer_relaciones | Llamadas del paso 2 |
| `entidades` | anclar | Aceptadas, cada una con `id` y evidencia ya literal |
| `relaciones` | anclar, extraer_relaciones | Enlaces por id y relaciones con otros ADR |
| `nuevas` | anclar | Ids aceptados en el último anclaje, aún sin enlazar |
| `ids_usados` | anclar, extraer_relaciones | Todos los ids asignados, también los eliminados, para no reutilizarlos |
| `pendientes` | anclar, extraer_relaciones | `{llamada, motivo}` que no se aceptaron |
| `conteo` | anclar, extraer_relaciones | literales, anclados, rescatados, reemplazados, eliminados, pendientes_iniciales |
| `filas`, `ids_filas`, `grafo` | escribir | La hoja, el id de cada fila y el grafo node-link |
| `errores`, `historial` | escribir, validar | Mensajes para Qwen e historial por intento |
| `intentos` | extraer_entidades, corregir | 1, 2 o 3 |

## 8. Paso 1: nodo `extraer_entidades` (líneas 212–234)

```python
def nodo_extraer_entidades(st):
    msg = chat([{"role": "system", "content": SISTEMA}, {"role": "user", "content": _pedido(st)}],
               herramientas=HERRAMIENTAS_ENTIDADES, registro=st["registro"],
               etiqueta=f"entidades|{st['repo']}|{st['archivo']}|1")
    return {"crudas": _llamadas(msg), "intentos": 1}
```

- `_pedido(st)` tiene el nombre del ADR, el repositorio y el texto completo.
- `chat()` (en `comun.py`) llama a Ollama con temperatura 0, semilla 42 y contexto de 16 384, y anota segundos y tokens en `registros/<registro>.jsonl`.
- `_llamadas(msg)` convierte cada `tool_call` en un diccionario `{argumentos..., "funcion": nombre}`.
- `_ficha` y `_fichas` (líneas 221–227) muestran una entidad o relación a Qwen como JSON con `id`, `function` y sus campos. Los usan el paso 2 y corregir.

## 9. Nodo `anclar` (líneas 237–413)

### 9.1 La función `anclar(texto, ev)` (líneas 237–270)

No cambió (Figura 4.3b; calibración en la explicación 08):
1. Si la evidencia está tal cual, devuelve similitud 1.
2. Si no, busca la ventana de palabras más parecida con `difflib`.
3. Si la similitud es ≥ 0,85, devuelve ese fragmento literal; si no, `None`.

`_nombra(nombre, ev)` exige que la evidencia de una alternativa contenga al menos la mitad de las palabras de su nombre. Así se evita que la frase de la decisión se use como evidencia de una opción.

### 9.2 `_Registro`: lo aceptado y cómo se modifica (líneas 294–404)

Es una clase auxiliar que usan `anclar` y `extraer_relaciones`. Copia las entidades, las relaciones y el conteo del estado, y ofrece cuatro operaciones:

**`entidad(c)`** procesa una entidad (Figura 4.3):
1. Ancla la evidencia. Si no se encuentra, la llamada queda **pendiente** con el motivo «the evidence does not appear verbatim (similarity s)».
2. Si es `alternative` y la evidencia no la nombra, queda pendiente.
3. Si ya hay una igual (misma función y evidencia), se descarta como duplicado.
4. **¿Corrige a una registrada?** Ocurre si trae `replaces` con un id de su mismo tipo, o si es una decisión o un estado (`UNICAS`) en un reintento y ya hay exactamente una. En ese caso **se reemplaza conservando el id**, de modo que sus relaciones siguen valiendo.
5. Si no corrige a nadie, recibe **un id nuevo** (`_nuevo_id`, que nunca reutiliza uno eliminado) y se apunta en `nuevas`.

**`relacion(c)`** procesa una relación (Figura 4.2):
- Los ids de sus extremos tienen que existir y ser del tipo correcto. Si Qwen escribe `alt9` y no existe, queda pendiente con «'alt9' is not the id of a recorded alternative».
- Los enlaces son **uno por sujeto**. Un segundo `argument_of` para `arg1` reemplaza al primero, así que no se pueden acumular.
- `adr_relation` comprueba el tipo, la dirección y que `other_adr` sea un archivo del repositorio. Después ancla su evidencia, que además **debe nombrar al otro ADR** por su número (`_nombra_adr`: «ADR-0011», «[#0012]», «ADR 0015»), y descarta duplicados. Es la misma idea que `_nombra` para las alternativas: una relación *declarada* tiene que mencionar al otro ADR. Sin este control, la primera corrida KGGen inventó un `relatesTo` en casi todos los ADR (precisión de relaciones 0,50).

**`eliminar(id)`** borra una entidad o relación y, **en cascada**, las relaciones que la usan. Si se borra `alt2`, también se borra «`dec1` elige `alt2`».

**`aplicar(crudas)`** sigue este orden: primero `remove`, luego entidades, luego relaciones. Así una relación puede apuntar a lo recién corregido y nunca a lo recién borrado.

### 9.3 El nodo (líneas 407–413)

```python
def nodo_anclar(st):
    reg = _Registro(st)
    reg.aplicar(st["crudas"])
    if not reg.reintento:
        reg.conteo["pendientes_iniciales"] = len(reg.pendientes)
    return {"entidades": ..., "relaciones": ..., "nuevas": ..., "ids_usados": ..., "pendientes": ..., "conteo": ...}
```

En el primer intento las `crudas` vienen de extraer_entidades; en un reintento, de corregir. Por eso anclar es también **donde se aplican las correcciones**. Los pendientes se recalculan en cada pasada: un pendiente que corregir no vuelve a enviar se pierde, y al final de los intentos cuenta como descartado.

Conteo:

| Clave | Qué cuenta |
|---|---|
| `literales` | Evidencia tal cual, en el primer intento |
| `anclados` | Evidencia parecida, sustituida por el literal |
| `rescatados` | Entidades nuevas aceptadas en un reintento |
| `reemplazados` | Correcciones por id |
| `eliminados` | Lo borrado por `remove` |

## 10. Paso 2: nodo `extraer_relaciones` (líneas 416–449)

```python
def nodo_extraer_relaciones(st):
    inicial = st["intentos"] == 1
    sujetos = None if inicial else set(nuevas)            # en un reintento, solo lo nuevo
    if not inicial and hay alternativas nuevas:
        sujetos |= ids de decision                        # una alternativa nueva puede ser la elegida
    herr = herramientas_relaciones(...), sin chosen_alternative si ya hay una elegida
    if not herr:
        return {"crudas_relaciones": []}                  # nada que enlazar: no se llama a Qwen
    pedido = texto + entidades con id + (relaciones ya registradas y nuevas) + otros ADR
             + "Subject and object must be ids from the entities list."
             + una línea de TAREA por cada función ofrecida
    ...
```

`TAREA` dice qué registrar con cada función:
- `chosen_alternative`: si la decisión adopta una de las alternativas.
- `argument_of`: para **cada** argumento.
- `normalized_status`: para **cada** estado.
- `adr_relation`: **solo** si el texto menciona otro ADR.

Sin estas líneas, Qwen se saltaba `chosen_alternative` (4/6 en la primera corrida). La descripción de `normalized` aclara que el valor es el **vigente**: «accepted, superseded by ADR-0011» se normaliza como `superseded`. Antes salía `accepted`, y «Superseded by ADR 0015» salía `rejected`.

- **Primer intento:** se pueden enlazar todas las entidades y se ofrece `adr_relation`.
- **Reintento:** solo se enlazan las entidades **nuevas** que dejó corregir, y `adr_relation` ya no se ofrece, porque las relaciones con otros ADR se corrigen en corregir. Si no hay nada nuevo que enlazar, el nodo **no llama a Qwen**.
- Las respuestas pasan por `_Registro.relacion` (sección 9.2), y sus pendientes se suman a los de anclar.

En el ejemplo, Qwen recibe la lista `alt1` PostgreSQL, `alt2` MySQL, `arg1`, `dec1`, `sta1`. Llama a `chosen_alternative(dec1, alt1)`, `argument_of(arg1, alt1)` y `normalized_status(sta1, accepted)`.

## 11. Nodo `escribir` (líneas 499–603)

### 11.1 De entidades y relaciones a filas (líneas 505–539)

`a_filas` devuelve las filas de la hoja (mismo formato que el gold) y, en paralelo, `ids`, el id de cada fila:
- **alternativa:** `elegida = 1` si su id está en algún `chosen_alternative`.
- **argumento:** la columna `alternativa` lleva el **nombre** de la alternativa enlazada por `argument_of`, que es lo que `construir()` usa para unir argumento y alternativa. Como el enlace es por id, no hace falta adivinar por parecido de nombres. La versión anterior usaba `_emparejar` y fallaba cuando Qwen escribía el nombre distinto.
- **estado:** `estado_normalizado` sale de `normalized_status`.
- **relación:** `direction` decide quién es `adr_nuevo` y quién `adr_afectado`.

### 11.2 `construir(filas)`

`construir(filas)` es el mismo código que el gold (Figura 4.4): comprueba cada fila y crea los nodos y aristas del esquema v1.1. Devuelve el grafo y los problemas por número de fila.

### 11.3 Errores con id (líneas 542–596)

- **`_nodos_de_filas`** reproduce los nombres que `construir()` da a los nodos (`<adr>_alt2`, `<adr>_status`, `rd_...`). Así cada hallazgo del validador sobre un nodo se puede traducir al id de la entidad.
- **`_para_qwen(origen, msg, ref, entidades)`** reescribe cada mensaje del validador, que está en español y usa columnas o propiedades del esquema, en términos de las funciones de Qwen **y del id afectado**:

| Mensaje del validador | Lo que lee Qwen |
|---|---|
| `'hasDecisionStatement' es Functional y tiene 2 valores` | `decision was recorded 2 times (dec1, dec2); an ADR has exactly one decision: remove the extra ones` |
| `argumento: la columna alternativa no coincide…` | `argument arg2: it is not linked to any recorded alternative; call argument_of for it` |
| `estado_normalizado '' no valido` / `StatusStatement sin hasNormalizedStatus` | `status sta1: it has no normalized value; call normalized_status for it` |
| `origen y destino son el mismo ADR` | `adr_relation rel1: an ADR cannot be related to itself` |

El nodo:

```python
def nodo_escribir(st):
    filas, ids = a_filas(st)
    G, problemas, _ = construir(filas)
    errores = [_para_qwen(filas[i]["elemento"], p, ids[i], st["entidades"]) for i, p in problemas]
    return {"filas": filas, "ids_filas": ids, "grafo": ..., "errores": errores}
```

## 12. Nodo `validar` (líneas 606–627)

1. `comprobar(G, corpus)` revisa el esquema, las aristas (dominio, rango, funcionales, disjuntas), los obligatorios, la integridad referencial y la fundamentación (Figura 4.5).
2. Se quedan los hallazgos de severidad *error* de **este** ADR (nodos de su id o `rd_`). Cada uno se pasa a su id (`_nodos_de_filas`) y se traduce con `_para_qwen`.
3. Si no hay ninguna fila `decision`: «missing decision: call the decision function exactly once».
   Si el texto tiene una línea o sección `Status` (`DECLARA_ESTADO`, una expresión regular) y no hay fila `estado`: «missing status: … call status». En la llamada de 12 funciones, Qwen a veces se salta el estado; este aviso lo recupera en el reintento.
4. Se quitan los mensajes repetidos. Al `historial` se añade: intento, errores, `crudas`, `crudas_relaciones`, pendientes, número de elementos, entidades, relaciones y fundamentadas.

Se eliminó `_soporte`, que comprobaba que la evidencia de cada alternativa la nombrara. Era redundante: anclar ya no acepta una alternativa que no se nombra.

## 13. Decisión de continuar y nodo `corregir` (líneas 452–496 y 630–631)

```python
def _siguiente(st):
    return "corregir" if (st["pendientes"] or st["errores"]) and st["intentos"] < MAX_INTENTOS else END
```

**`herramientas_corregir(st)`** ofrece:
- **Solo las funciones de entidad con un problema**: un pendiente de esa función o un error que la nombra (`_menciona`). Llevan `replaces` opcional (enum de los ids de su tipo).
  - Si la decisión registrada está bien, Qwen ni siquiera ve `decision`.
  - Es lo que hace que el reintento **corrija** en vez de volver a extraer. En `kggen3` corregir todavía recibía todas las funciones, y en home-assistant 0003 agregó drivers, alternativas y argumentos que nadie había pedido y que luego no pudo enlazar.
- **Las relaciones**, con los enums de los ids actuales. `adr_relation` también lleva `replaces`.
- **`remove(id)`**, con todos los ids registrados.

**`nodo_corregir`** arma el pedido:
1. Texto del ADR.
2. Entidades y relaciones registradas **con su id** («no las repitas»).
3. Cada pendiente con su problema y la instrucción de copiar un fragmento continuo y exacto.
4. Los errores del validador.
5. «Para corregir, `replaces` = id; para borrar, `remove`; no añadas una segunda copia».

Después:
- Las llamadas a funciones **no ofrecidas se ignoran**.
- Devuelve `crudas` (las correcciones) e `intentos + 1`, y el grafo vuelve a **anclar**.

**Por qué este diseño (Figura 4.5).**
- *Antes del 2026-10-25*, corregir solo podía **añadir**. Cuando Qwen volvía a llamar a `decision`, había una decisión más en cada intento: remix-run 0003 y 0012 pasaron de 3 a 4 y a 5 decisiones, y cloudfoundry 0005 acabó con 2. Esos eran 3 de los errores finales de desarrollo.
- *Ahora* hay tres salvaguardas:
  1. Se corrige **por id**: `replaces` y `remove`.
  2. `decision` y `status` reemplazan a la registrada en un reintento.
  3. Solo se ofrecen las funciones de lo que tiene un problema; si la decisión está bien, `decision` ni se ofrece.
- Sigue el patrón de **Reflexion** (Shinn et al., 2023): un evaluador dice si pasó, la retroalimentación vuelve al generador y hay un máximo de intentos. La diferencia es que aquí la retroalimentación **la escribe el código** (el validador y el anclaje), no otro LLM. Así no depende de que un modelo de 4B diagnostique su propio error.
- Ninguno de los trabajos revisados acumula resultados entre intentos:
  - Reflexion rehace la trayectoria completa.
  - KARMA y ODKE+ descartan lo que falla.

  Reemplazar o eliminar por id es coherente con ellos.

Una versión todavía anterior pedía rehacer **todas** las llamadas en cada reintento y rescató 0 de 17 ADR, porque Qwen volvía a parafrasear las mismas evidencias. Por eso corregir recibe solo lo pendiente y los errores.

## 14. Montaje del grafo LangGraph (líneas 634–649)

```python
def construir_pipeline(checkpointer=None):
    g = StateGraph(Estado)
    g.add_node("extraer_entidades", nodo_extraer_entidades)
    g.add_node("anclar", nodo_anclar)
    g.add_node("extraer_relaciones", nodo_extraer_relaciones)
    g.add_node("escribir", nodo_escribir)
    g.add_node("validar", nodo_validar)
    g.add_node("corregir", nodo_corregir)
    g.set_entry_point("extraer_entidades")
    g.add_edge("extraer_entidades", "anclar")
    g.add_edge("anclar", "extraer_relaciones")
    g.add_edge("extraer_relaciones", "escribir")
    g.add_edge("escribir", "validar")
    g.add_conditional_edges("validar", _siguiente, {"corregir": "corregir", END: END})
    g.add_edge("corregir", "anclar")
    return g.compile(checkpointer=checkpointer)
```

- Seis nodos: tres llaman a Qwen (`extraer_entidades`, `extraer_relaciones`, `corregir`) y tres son código (`anclar`, `escribir`, `validar`).
- Las aristas son fijas y el único ciclo es el reintento: el pipeline es **determinista**, no un orquestador.
- El reintento va de `corregir` a `anclar` y **pasa otra vez por `extraer_relaciones`**, para enlazar lo nuevo. No repite `extraer_entidades`.

## 15. Checkpointing y programa principal (líneas 652–751)

### 15.1 Qué es el checkpointing

Cada vez que un nodo termina, LangGraph escribe una **foto del estado** (un *checkpoint*) en una base SQLite. Las fotos de un mismo ADR forman un **hilo** (`thread_id`). Sirve para las dos cosas que pide la planificación (fase 3):

1. **Reanudar** sin repetir trabajo. Si la corrida se corta en mitad de un ADR (Ollama caído, corte de luz), al volver a correr retoma desde el último nodo terminado.
2. **Depurar.** Con `--inspeccionar` se ve qué dejó cada nodo y en qué etapa nació un error.

```python
def checkpointer(particion_sufijo: str) -> SqliteSaver:
    (DATOS / "checkpoints").mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATOS / "checkpoints" / f"{particion_sufijo}.sqlite", check_same_thread=False)
    return SqliteSaver(conn)

def config_adr(repo, archivo):
    return {"configurable": {"thread_id": f"{repo}|{archivo}"}, "recursion_limit": 40}
```

- Hay una base por partición (y por `--sufijo`). Está dentro de `datos/`, que no se sube al repositorio: el estado contiene el texto de los ADR, y 41 de ellos no se pueden redistribuir (O3).
- Un hilo por ADR, con la clave `repo|archivo`.
- `recursion_limit: 40` es una red de seguridad. El máximo real es 15 pasos: 5 nodos en el primer intento, más 2 reintentos × 5 nodos (corregir, anclar, extraer_relaciones, escribir, validar).

### 15.2 Correr un ADR

`correr_adr` mira la última foto del hilo (`get_state`):

| Caso | Cómo se reconoce | Qué hace |
|---|---|---|
| Se cortó a medias | `previo.next` no está vacío | `invoke(None, cfg)`: sigue desde ese nodo con el estado guardado |
| Terminó, pero el programa murió antes de escribir el JSON | sin nodos pendientes y con `historial` | devuelve ese estado sin llamar a Qwen |
| Nunca se corrió (o `--rehacer`) | hilo vacío | estado inicial (con `entidades` y `relaciones` vacías) desde `extraer_entidades` |

- `--rehacer` borra antes el hilo (`delete_thread`).
- Devuelve también `reanudado`, que se guarda en el resumen.

### 15.3 Inspeccionar un ADR

```
python pipeline.py --particion desarrollo --inspeccionar "repo|archivo.md"
```

Ejemplo con Qwen simulado. En el primer intento hay una entidad inventada, un id inexistente y dos decisiones; en el segundo, corregir borra `dec2`, reemplaza `dec1` y enlaza `arg2`:

```
paso  1  extraer_entidades  intento=1  crudas=9  entidades=0  relaciones=0  pendientes=0  filas=0  errores=0
paso  2  anclar             intento=1  crudas=9  entidades=8  relaciones=0  pendientes=1  filas=0  errores=0
paso  3  extraer_relaciones intento=1  crudas=9  entidades=8  relaciones=3  pendientes=2  filas=0  errores=0
paso  4  escribir           intento=1  crudas=9  entidades=8  relaciones=3  pendientes=2  filas=8  errores=1
           - argument arg2: it is not linked to any recorded alternative; call argument_of for it
paso  5  validar            intento=1  crudas=9  entidades=8  relaciones=3  pendientes=2  filas=8  errores=2
           - argument arg2: it is not linked to any recorded alternative; call argument_of for it
           - decision was recorded 2 times (dec1, dec2); an ADR has exactly one decision: remove the extra ones
paso  6  corregir           intento=2  crudas=4  ...
paso  7  anclar             intento=2  crudas=4  entidades=8  relaciones=4  pendientes=0  ...
paso  8  extraer_relaciones intento=2  ...   (nada nuevo que enlazar: no llama a Qwen)
paso  9  escribir           intento=2  ...  errores=0
paso 10  validar            intento=2  ...  errores=0
siguiente: fin
```

La foto de cada paso es el estado **después** de ese nodo. Para saber qué produjo un nodo, se compara su línea con la anterior.

### 15.4 Programa principal

- `--particion` vale `desarrollo` por defecto. `prueba` hay que pedirla explícitamente.
- `--limite N` corre solo los N primeros; `--adr` corre uno concreto.
- `--sufijo` separa las salidas de una variante: grafos, corridas, registro y checkpoints. La versión KGGen se corrió con `--sufijo kggen`.
- `--inspeccionar` no corre nada.

El bucle por ADR (Figura 4.0):
1. Salta los que ya tienen grafo, salvo con `--rehacer`.
2. Llama a `correr_adr`.
3. Escribe `datos/grafos/<partición>/<adr>.json` con filas, grafo e historial.
4. Añade una línea a `datos/corridas/<partición>.jsonl` con intentos, segundos, `reanudado`, errores finales, elementos, el conteo y los descartados.
5. Imprime OK/ERR.

## 16. Resultados en desarrollo (2026-10-25)

Bloque 1 sobre los 10 ADR anotados de desarrollo (`evaluar_b1.py --variante ...`) y costo sobre los 24:

| | Anterior (`desarrollo`) | KGGen v1 (`_kggen`) | v2 (`_kggen2`) | v3 (`_kggen3`) | **v4 (`_kggen4`, vigente)** |
|---|---|---|---|---|---|
| Decisión F1 | 1,00 | 1,00 | 1,00 | 1,00 | **1,00** |
| Alternativas F1 | 0,94 | 0,94 | 0,94 | 0,96 | **0,96** |
| Relaciones F1 | 1,00 | 0,67 | 1,00 | 1,00 | **1,00** |
| Alternativa elegida | 5/6 | 4/6 | 6/6 | 6/6 | **6/6** |
| Estado normalizado | 7/7 | 4/7 | 5/7 | 7/7 | **7/7** |
| No fundamentados | 0 % | 0 % | 0 % | 0 % | **0 %** |
| ADR con errores finales (de 24) | 3 | 0 | 0 | 1 | **0** |
| Segundos por ADR | 28,0 | 14,2 | 17,5 | 17,7 | **15,2** |
| Intentos medios | 1,67 | 1,25 | 1,33 | 1,50 | 1,71 |

Qué cambió en cada versión:

| Versión | Cambio |
|---|---|
| Anterior | extraer → decidir → anclar, con enlaces por nombre. Los 3 errores eran decisiones acumuladas por el reintento |
| v1 | Estructura KGGen: entidades → anclar → relaciones por id; corregir por id |
| v2 | `_nombra_adr`, aviso «missing status» y líneas `TAREA` en el pedido del paso 2 |
| v3 | Descripción del estado normalizado vigente |
| v4 | Corregir solo recibe las funciones con un problema |

Todos estos ajustes se hicieron en **desarrollo**; prueba no se ha tocado.

Pendientes de este archivo: asignación de tema (CQ4/CQ8) y quitar el import de `TESIS`.
