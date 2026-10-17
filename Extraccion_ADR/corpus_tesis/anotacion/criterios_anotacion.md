# Criterios de anotación acordados durante la anotación del gold

Complementan `guia_anotacion.md`. Son las reglas que se fijaron mientras se
anotaban los 45 ADR (bitácoras del 2026-09-28, 2026-09-29 y 2026-10-17) y que
la guía no recoge. Con ellas se anotó el gold congelado el 2026-10-17
(`gold_congelado.json`) y se instruye al anotador automático
(`Prototipo/anotar_gemini.py`).

**Prevalencia.** La §0 de la guía (esquema v1.1) prevalece sobre las §2–§3,
que vienen de la v1.0. En particular, el apartado «Lo que no se anota» de la §3
ya no vale: participantes, contexto, consecuencias y pros y contras **sí** se
anotan en la v1.1.

## Decisión y alternativas

- **(a)** Una decisión que adopta varias cosas a la vez («Explore both…») es
  una sola decisión. Si lo adoptado está en el contexto y no en una lista de
  opciones, no hay alternativas.
- **(b)** Sin lista de opciones no hay alternativas. Una frase como
  «Implicitly considered, not formally evaluated» va como `info_adicional`.
- **(f)** Las sub-decisiones (p. ej. «Deploy on dedicated VM…») van como
  `info_adicional`, porque solo hay una decisión por ADR.
- **(m)** Una variante con encabezado propio («Option 2A») es una alternativa
  más y puede ser la elegida. Las reglas comunes a todas las opciones no son
  alternativas.
- Una lista explícita de opciones fuera de `Considered Options` (p. ej.
  `### Other options` dentro de `## Context`, «Alternatives to … include:»)
  cuenta como sección de opciones. Si la opción elegida no está en esa lista,
  se aplica la regla de la opción no listada (guía §3).
- Las decisiones tomadas antes que el ADR cita como antecedente («We made a
  decision … to drop X») no son la decisión del ADR ni alternativas.

## Justificación, argumentos y consecuencias

- **(c)** Las frases de Decision Outcome que explican **por qué** se eligió son
  `justificacion`. Lo que cambia o cuesta **por haber elegido** es
  `consecuencia`, aunque esté en Decision Outcome. Sin marca Good/Bad, la
  polaridad se juzga (p. ej. saltarse la verificación CSRF = negativa).
- **(d)** Los puntos que razonan contra otras opciones dentro de Decision
  Outcome son `justificacion`, no `argumento`. Un argumento exige una
  alternativa concreta.
- **(n)** Los pros y contras incrustados en la descripción de cada opción
  (`Considered Options`, `Alternatives considered`, `Other options`) se anotan
  como `argumento` ligado a esa alternativa.
- **(e)** La justificación puede ser un fragmento de la frase de decisión
  («the mandated CMS for DfE projects»).
- **(j)** Manda el contenido, no la sección: «This was selected as it is
  written in Node.js … and will allow us to extend …» es justificación entera;
  la segunda parte es una razón coordinada, no una consecuencia.
- **(k)** La evidencia previa que respalda la elección («We have tested with
  all of our services and it appears to meet our needs») es `justificacion`,
  no `confirmacion`. La Confirmation de MADR es un mecanismo de verificación
  continua del cumplimiento.
- **(o)** `Risks and constraints` e `Implications` son consecuencias (los
  riesgos, negativas). `Outcomes` son consecuencias neutras.
- Una fila `consecuencia` por punto de la lista, con la primera frase del punto
  como evidencia. La frase introductoria que solo anuncia los puntos no se
  anota. Las subsecciones dentro de `## Consequences` son consecuencias.

## Contexto, criterios e información adicional

- **(l)** Las subsecciones del contexto (We need, Use cases, Constraints,
  However, listas de cambios) son contexto: solo se anota el primer párrafo.
  No se deducen `driver` sin un encabezado de drivers.
- **(i)** Una sección Follow-up / Migration Trigger, con condiciones para una
  decisión futura, es `info_adicional` (una fila con la frase principal), no
  consecuencia, confirmación ni relación.
- **(r)** Una condición del tipo «We will revisit / should revisit if…» es
  `info_adicional`.
- **(s)** Una política de pruebas (p. ej. probar cada polyfill) no es
  confirmación, sino `info_adicional`.
- **(t)** `Contributors` no se anota como participante.

## Estado, fecha, tema y relaciones

- **(h)** «[deprecated] | [superseded] by» se normaliza como `superseded`.
- **(u)** «In progress» se normaliza como `proposed`.
- **Fecha.** Si hay `Last Updated` (o `date`), se usa esa. Si solo hay
  `Created`, se usa `Created`. Si no hay ninguna fecha, no hay fila `fecha`.
- **(g)** El tema nombra de qué trata la decisión, no el título ni la solución
  elegida (`content storage`, no `use contentful`). En minúsculas y en inglés.
  Los ADR que tratan la misma cuestión llevan la misma etiqueta.
- **(p)** Una referencia a un ADR que no está en el corpus pasa a
  `info_adicional`.
- **(q)** Si el ADR nuevo cita al viejo sin declarar el reemplazo («our last
  decision»), no se crea `relatesTo`: el reemplazo lo declara solo el viejo.
- Un enlace a otro ADR cuenta como referencia explícita aunque apunte a
  `.html` en lugar de `.md`.
