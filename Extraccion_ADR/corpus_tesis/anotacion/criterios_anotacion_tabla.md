# Criterios de anotación en tabla

Versión en tabla de `criterios_anotacion.md`, que sigue siendo la fuente: su
sha256 está registrado en `corrida.json` del anotador automático, así que no
se modifica. Las reglas sin letra se marcan con «—».

**Prevalencia.** La §0 de `guia_anotacion.md` (esquema v1.1) prevalece sobre
las §2–§3 (v1.0). «Lo que no se anota» de la §3 ya no vale: participantes,
contexto, consecuencias y pros y contras **sí** se anotan.

## Decisión y alternativas

| Regla | Situación en el ADR | Se anota como | Ejemplo |
|---|---|---|---|
| (a) | La decisión adopta varias cosas a la vez | Una sola `decision`; sin alternativas si lo adoptado está en el contexto y no en una lista | «Explore both…» |
| (b) | No hay lista de opciones | Sin `alternativa`; la frase sobre opciones implícitas va a `info_adicional` | «Implicitly considered, not formally evaluated» |
| (f) | Sub-decisiones dentro del ADR | `info_adicional` (solo hay una decisión por ADR) | «Deploy on dedicated VM…» |
| (m) | Variante con encabezado propio | Una `alternativa` más (puede ser la elegida); las reglas comunes a todas las opciones no son alternativas | «Option 2A» |
| — | Lista explícita de opciones fuera de `Considered Options` | Cuenta como sección de opciones; si la elegida no está, se aplica la regla de la opción no listada (guía §3) | `### Other options` en Context; «Alternatives to … include:» |
| — | Decisión previa citada como antecedente | Ni `decision` ni `alternativa` | «We made a decision … to drop X» |

## Justificación, argumentos y consecuencias

| Regla | Situación en el ADR | Se anota como | Ejemplo |
|---|---|---|---|
| (c) | Frase de Decision Outcome que explica **por qué** se eligió | `justificacion` | — |
| (c) | Lo que cambia o cuesta **por haber elegido**, aunque esté en Decision Outcome | `consecuencia`; sin marca Good/Bad la polaridad se juzga | Saltarse la verificación CSRF = negativa |
| (d) | Puntos de Decision Outcome que razonan contra otras opciones | `justificacion`, no `argumento` (un argumento exige una alternativa concreta) | — |
| (n) | Pros y contras incrustados en la descripción de cada opción | `argumento` ligado a esa alternativa | En `Considered Options`, `Alternatives considered`, `Other options` |
| (e) | La razón es solo un fragmento de la frase de decisión | `justificacion` con ese fragmento | «the mandated CMS for DfE projects» |
| (j) | Razón coordinada que parece consecuencia | `justificacion` entera: manda el contenido, no la sección | «This was selected as it is written in Node.js … and will allow us to extend …» |
| (k) | Evidencia previa que respalda la elección | `justificacion`, no `confirmacion` | «We have tested with all of our services and it appears to meet our needs» |
| (o) | `Risks and constraints`, `Implications` | `consecuencia` (riesgos = negativa) | — |
| (o) | `Outcomes` | `consecuencia` neutra | — |
| — | Lista de puntos en Consequences | Una `consecuencia` por punto, con la primera frase del punto; la frase introductoria no se anota; las subsecciones de `## Consequences` también son consecuencias | «Impact on Pipeline Service and Sprayproxy» (Konflux) |

## Contexto, criterios e información adicional

| Regla | Situación en el ADR | Se anota como | Ejemplo |
|---|---|---|---|
| (l) | Subsecciones del contexto | `contexto`, solo el primer párrafo; no se deducen `driver` sin encabezado de drivers | We need, Use cases, Constraints, However, listas de cambios |
| (i) | Sección Follow-up / Migration Trigger | `info_adicional`, una fila con la frase principal (no consecuencia, confirmación ni relación) | — |
| (r) | Condición para revisar la decisión | `info_adicional` | «We will revisit / should revisit if…» |
| (s) | Política de pruebas | `info_adicional`, no `confirmacion` | Probar cada polyfill |
| (t) | `Contributors` | No se anota como `participante` | — |

## Estado, fecha, tema y relaciones

| Regla | Situación en el ADR | Se anota como | Ejemplo |
|---|---|---|---|
| (h) | «[deprecated] \| [superseded] by» | Estado normalizado `superseded` | — |
| (u) | «In progress» | Estado normalizado `proposed` | — |
| Fecha | `Last Updated` o `date` / solo `Created` / ninguna | Se usa `Last Updated` (o `date`); si no, `Created`; sin fecha no hay fila `fecha` | Konflux 42: solo `Created: 2023-10-24` |
| (g) | Tema de la decisión | De qué trata la decisión, no el título ni la solución; minúsculas, en inglés; misma etiqueta para la misma cuestión | `content storage`, no `use contentful` |
| (p) | Referencia a un ADR que no está en el corpus | `info_adicional` | — |
| (q) | El ADR nuevo cita al viejo sin declarar el reemplazo | No se crea `relatesTo`; el reemplazo lo declara solo el viejo | «our last decision» |
| — | Enlace a otro ADR que apunta a `.html` | Cuenta como referencia explícita | `[ADR-0031 Sprayproxy](0031-sprayproxy.html)` |
