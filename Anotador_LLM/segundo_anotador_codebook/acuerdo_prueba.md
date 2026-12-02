# Acuerdo humano (gold congelado) vs Gemini (final)

Hoja de Gemini: `anotaciones_gemini.csv` · ADR: 35 · particion prueba

## 1. Estructural (CQ1-8)

| Medida | Valor |
|---|---|
| Decision coincidente | 35/35 |
| Alternativas P / R / F1 (gold = referencia) | 0.93 / 0.93 / 0.93 (tp=43, gemini=46, gold=46) |
| Alternativa elegida coincidente | 11/14 |
| Estado normalizado: acuerdo / kappa | 35/35 / 1.00 |
| Relaciones P / R / F1 | 0.95 / 0.88 / 0.91 (tp=21, gemini=22, gold=24) |
| Tema, pares del mismo repositorio: acuerdo / kappa | 49/50 / 0.95 |

## 2. Elementos con evidencia (todas las categorias)

Deteccion: P=0.85 R=0.80 F1=0.82 (emparejadas=448, gemini=524, gold=563)

Categoria sobre los emparejados: acuerdo 436/448, kappa = 0.97
Polaridad (argumento y consecuencia): acuerdo 130/158, kappa = 0.72

Matriz de confusion (filas: gold; columnas: Gemini; «sin par» = no emparejada):

| gold \ Gemini | alternativa | argumento | consecuencia | contexto | decision | driver | estado | info_adicional | justificacion | participante | problema | relacion | sin par |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| alternativa | 43 |  |  |  |  |  |  | 1 |  |  |  |  | 2 |
| argumento |  | 45 |  |  |  |  |  |  | 4 |  |  |  | 30 |
| consecuencia |  |  | 113 |  |  |  |  |  |  |  |  |  | 27 |
| contexto |  |  |  | 31 |  |  |  |  | 1 |  |  |  | 4 |
| decision |  |  |  |  | 35 |  |  |  |  |  |  |  |  |
| driver |  |  |  |  |  | 32 |  |  |  |  |  |  |  |
| estado |  |  |  |  |  |  | 33 |  |  |  |  |  |  |
| info_adicional |  |  | 1 |  |  |  |  | 23 |  |  |  | 1 | 34 |
| justificacion |  |  |  |  |  |  |  | 2 | 35 |  |  |  | 11 |
| participante |  |  |  |  |  |  |  |  |  | 14 |  |  |  |
| problema |  |  |  |  |  |  |  |  |  |  | 12 |  | 5 |
| relacion |  |  |  | 1 |  |  |  |  |  |  | 1 | 20 | 2 |
| sin par | 3 | 4 | 7 |  |  |  |  | 47 | 8 |  | 6 | 1 | |

Por categoria (deteccion con la categoria del gold; kappa de una categoria frente al resto):

| Categoria | gold | Gemini | P | R | F1 | kappa |
|---|---|---|---|---|---|---|
| alternativa | 46 | 46 | 0.93 | 0.93 | 0.93 | 0.99 |
| argumento | 79 | 49 | 0.92 | 0.57 | 0.70 | 0.95 |
| consecuencia | 140 | 121 | 0.93 | 0.81 | 0.87 | 0.99 |
| contexto | 36 | 32 | 0.97 | 0.86 | 0.91 | 0.97 |
| decision | 35 | 35 | 1.00 | 1.00 | 1.00 | 1.00 |
| driver | 32 | 32 | 1.00 | 1.00 | 1.00 | 1.00 |
| estado | 33 | 33 | 1.00 | 1.00 | 1.00 | 1.00 |
| info_adicional | 59 | 73 | 0.32 | 0.39 | 0.35 | 0.90 |
| justificacion | 48 | 48 | 0.73 | 0.73 | 0.73 | 0.90 |
| participante | 14 | 14 | 1.00 | 1.00 | 1.00 | 1.00 |
| problema | 17 | 19 | 0.63 | 0.71 | 0.67 | 0.96 |
| relacion | 24 | 22 | 0.91 | 0.83 | 0.87 | 0.93 |
