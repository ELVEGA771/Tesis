# Acuerdo humano (gold congelado) vs Gemini (final)

Hoja de Gemini: `anotaciones_gemini.csv` · ADR: 43

## 1. Estructural (CQ1-8)

| Medida | Valor |
|---|---|
| Decision coincidente | 43/43 |
| Alternativas P / R / F1 (gold = referencia) | 0.94 / 0.95 / 0.94 (tp=60, gemini=64, gold=63) |
| Alternativa elegida coincidente | 15/18 |
| Estado normalizado: acuerdo / kappa | 43/43 / 1.00 |
| Relaciones P / R / F1 | 0.96 / 0.89 / 0.93 (tp=25, gemini=26, gold=28) |
| Tema, pares del mismo repositorio: acuerdo / kappa | 52/53 / 0.96 |

## 2. Elementos con evidencia (todas las categorias)

Deteccion: P=0.85 R=0.82 F1=0.83 (emparejadas=539, gemini=635, gold=657)

Categoria sobre los emparejados: acuerdo 527/539, kappa = 0.97
Polaridad (argumento y consecuencia): acuerdo 141/174, kappa = 0.70

Matriz de confusion (filas: gold; columnas: Gemini; «sin par» = no emparejada):

| gold \ Gemini | alternativa | argumento | consecuencia | contexto | decision | driver | estado | info_adicional | justificacion | participante | problema | relacion | sin par |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| alternativa | 60 |  |  |  |  |  |  | 1 |  |  |  |  | 2 |
| argumento |  | 51 |  |  |  |  |  |  | 4 |  |  |  | 30 |
| consecuencia |  |  | 123 |  |  |  |  |  |  |  |  |  | 27 |
| contexto |  |  |  | 39 |  |  |  |  | 1 |  |  |  | 4 |
| decision |  |  |  |  | 43 |  |  |  |  |  |  |  |  |
| driver |  |  |  |  |  | 35 |  |  |  |  |  |  |  |
| estado |  |  |  |  |  |  | 38 |  |  |  |  |  |  |
| info_adicional |  |  | 1 |  |  |  |  | 37 |  |  |  | 1 | 34 |
| justificacion |  |  |  |  |  |  |  | 2 | 49 |  |  |  | 11 |
| participante |  |  |  |  |  |  |  |  |  | 14 |  |  |  |
| problema |  |  |  |  |  |  |  |  |  |  | 14 |  | 8 |
| relacion |  |  |  | 1 |  |  |  |  |  |  | 1 | 24 | 2 |
| sin par | 4 | 7 | 11 |  |  |  |  | 57 | 9 |  | 7 | 1 | |

Por categoria (deteccion con la categoria del gold; kappa de una categoria frente al resto):

| Categoria | gold | Gemini | P | R | F1 | kappa |
|---|---|---|---|---|---|---|
| alternativa | 63 | 64 | 0.94 | 0.95 | 0.94 | 0.99 |
| argumento | 85 | 58 | 0.88 | 0.60 | 0.71 | 0.96 |
| consecuencia | 150 | 135 | 0.91 | 0.82 | 0.86 | 0.99 |
| contexto | 44 | 40 | 0.97 | 0.89 | 0.93 | 0.97 |
| decision | 43 | 43 | 1.00 | 1.00 | 1.00 | 1.00 |
| driver | 35 | 35 | 1.00 | 1.00 | 1.00 | 1.00 |
| estado | 38 | 38 | 1.00 | 1.00 | 1.00 | 1.00 |
| info_adicional | 73 | 97 | 0.38 | 0.51 | 0.44 | 0.93 |
| justificacion | 62 | 63 | 0.78 | 0.79 | 0.78 | 0.93 |
| participante | 14 | 14 | 1.00 | 1.00 | 1.00 | 1.00 |
| problema | 22 | 22 | 0.64 | 0.64 | 0.64 | 0.96 |
| relacion | 28 | 26 | 0.92 | 0.86 | 0.89 | 0.94 |
