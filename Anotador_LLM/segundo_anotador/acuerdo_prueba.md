# Acuerdo humano (gold congelado) vs Gemini (final)

Hoja de Gemini: `anotaciones_gemini.csv` · ADR: 35 · particion prueba

## 1. Estructural (CQ1-8)

| Medida | Valor |
|---|---|
| Decision coincidente | 35/35 |
| Alternativas P / R / F1 (gold = referencia) | 0.93 / 0.93 / 0.93 (tp=43, gemini=46, gold=46) |
| Alternativa elegida coincidente | 11/14 |
| Estado normalizado: acuerdo / kappa | 35/35 / 1.00 |
| Relaciones P / R / F1 | 0.96 / 0.92 / 0.94 (tp=22, gemini=23, gold=24) |
| Tema, pares del mismo repositorio: acuerdo / kappa | 49/50 / 0.95 |

## 2. Elementos con evidencia (todas las categorias)

Deteccion: P=0.92 R=0.73 F1=0.82 (emparejadas=411, gemini=445, gold=563)

Categoria sobre los emparejados: acuerdo 405/411, kappa = 0.98
Polaridad (argumento y consecuencia): acuerdo 134/164, kappa = 0.71

Matriz de confusion (filas: gold; columnas: Gemini; «sin par» = no emparejada):

| gold \ Gemini | alternativa | argumento | consecuencia | contexto | decision | driver | estado | info_adicional | justificacion | participante | problema | relacion | sin par |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| alternativa | 43 |  |  |  |  |  |  |  |  |  |  |  | 3 |
| argumento |  | 49 |  |  |  |  |  |  |  |  |  |  | 30 |
| consecuencia |  |  | 115 |  |  |  |  | 1 |  |  |  |  | 24 |
| contexto |  |  |  | 31 |  |  |  |  | 1 |  |  |  | 4 |
| decision |  |  |  |  | 35 |  |  |  |  |  |  |  |  |
| driver |  |  |  |  |  | 32 |  |  |  |  |  |  |  |
| estado |  |  |  |  |  |  | 33 |  |  |  |  |  |  |
| info_adicional |  |  | 1 |  |  |  |  | 11 | 1 |  |  | 1 | 45 |
| justificacion |  |  |  |  |  |  |  |  | 31 |  |  |  | 17 |
| participante |  |  |  |  |  |  |  |  |  | 3 |  |  | 11 |
| problema |  |  |  |  |  |  |  |  |  |  | 1 |  | 16 |
| relacion |  |  |  | 1 |  |  |  |  |  |  |  | 21 | 2 |
| sin par | 3 | 5 | 7 |  |  |  |  | 10 | 6 |  | 2 | 1 | |

Por categoria (deteccion con la categoria del gold; kappa de una categoria frente al resto):

| Categoria | gold | Gemini | P | R | F1 | kappa |
|---|---|---|---|---|---|---|
| alternativa | 46 | 46 | 0.93 | 0.93 | 0.93 | 1.00 |
| argumento | 79 | 54 | 0.91 | 0.62 | 0.74 | 1.00 |
| consecuencia | 140 | 123 | 0.93 | 0.82 | 0.87 | 0.99 |
| contexto | 36 | 32 | 0.97 | 0.86 | 0.91 | 0.97 |
| decision | 35 | 35 | 1.00 | 1.00 | 1.00 | 1.00 |
| driver | 32 | 32 | 1.00 | 1.00 | 1.00 | 1.00 |
| estado | 33 | 33 | 1.00 | 1.00 | 1.00 | 1.00 |
| info_adicional | 59 | 22 | 0.50 | 0.19 | 0.27 | 0.84 |
| justificacion | 48 | 39 | 0.79 | 0.65 | 0.71 | 0.97 |
| participante | 14 | 3 | 1.00 | 0.21 | 0.35 | 1.00 |
| problema | 17 | 3 | 0.33 | 0.06 | 0.10 | 1.00 |
| relacion | 24 | 23 | 0.91 | 0.88 | 0.89 | 0.95 |
