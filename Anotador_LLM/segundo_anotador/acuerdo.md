# Acuerdo humano (gold congelado) vs Gemini (final)

Hoja de Gemini: `anotaciones_gemini.csv` · ADR: 43

## 1. Estructural (CQ1-8)

| Medida | Valor |
|---|---|
| Decision coincidente | 43/43 |
| Alternativas P / R / F1 (gold = referencia) | 0.94 / 0.95 / 0.94 (tp=60, gemini=64, gold=63) |
| Alternativa elegida coincidente | 15/18 |
| Estado normalizado: acuerdo / kappa | 43/43 / 1.00 |
| Relaciones P / R / F1 | 0.96 / 0.93 / 0.95 (tp=26, gemini=27, gold=28) |
| Tema, pares del mismo repositorio: acuerdo / kappa | 52/53 / 0.96 |

## 2. Elementos con evidencia (todas las categorias)

Deteccion: P=0.91 R=0.74 F1=0.82 (emparejadas=486, gemini=532, gold=657)

Categoria sobre los emparejados: acuerdo 480/486, kappa = 0.99
Polaridad (argumento y consecuencia): acuerdo 144/180, kappa = 0.69

Matriz de confusion (filas: gold; columnas: Gemini; «sin par» = no emparejada):

| gold \ Gemini | alternativa | argumento | consecuencia | contexto | decision | driver | estado | info_adicional | justificacion | participante | problema | relacion | sin par |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| alternativa | 58 |  |  |  |  |  |  |  |  |  |  |  | 5 |
| argumento |  | 55 |  |  |  |  |  |  |  |  |  |  | 30 |
| consecuencia |  |  | 125 |  |  |  |  | 1 |  |  |  |  | 24 |
| contexto |  |  |  | 39 |  |  |  |  | 1 |  |  |  | 4 |
| decision |  |  |  |  | 43 |  |  |  |  |  |  |  |  |
| driver |  |  |  |  |  | 35 |  |  |  |  |  |  |  |
| estado |  |  |  |  |  |  | 38 |  |  |  |  |  |  |
| info_adicional |  |  | 1 |  |  |  |  | 11 | 1 |  |  | 1 | 59 |
| justificacion |  |  |  |  |  |  |  |  | 45 |  |  |  | 17 |
| participante |  |  |  |  |  |  |  |  |  | 3 |  |  | 11 |
| problema |  |  |  |  |  |  |  |  |  |  | 3 |  | 19 |
| relacion |  |  |  | 1 |  |  |  |  |  |  |  | 25 | 2 |
| sin par | 6 | 8 | 11 |  |  |  |  | 12 | 6 |  | 2 | 1 | |

Por categoria (deteccion con la categoria del gold; kappa de una categoria frente al resto):

| Categoria | gold | Gemini | P | R | F1 | kappa |
|---|---|---|---|---|---|---|
| alternativa | 63 | 64 | 0.91 | 0.92 | 0.91 | 1.00 |
| argumento | 85 | 63 | 0.87 | 0.65 | 0.74 | 1.00 |
| consecuencia | 150 | 137 | 0.91 | 0.83 | 0.87 | 0.99 |
| contexto | 44 | 40 | 0.97 | 0.89 | 0.93 | 0.97 |
| decision | 43 | 43 | 1.00 | 1.00 | 1.00 | 1.00 |
| driver | 35 | 35 | 1.00 | 1.00 | 1.00 | 1.00 |
| estado | 38 | 38 | 1.00 | 1.00 | 1.00 | 1.00 |
| info_adicional | 73 | 24 | 0.46 | 0.15 | 0.23 | 0.84 |
| justificacion | 62 | 53 | 0.85 | 0.73 | 0.78 | 0.98 |
| participante | 14 | 3 | 1.00 | 0.21 | 0.35 | 1.00 |
| problema | 22 | 5 | 0.60 | 0.14 | 0.22 | 1.00 |
| relacion | 28 | 27 | 0.93 | 0.89 | 0.91 | 0.96 |
