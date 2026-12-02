# Acuerdo humano (gold congelado) vs Gemini (final)

Hoja de Gemini: `anotaciones_gemini.csv` · ADR: 8 · particion desarrollo

## 1. Estructural (CQ1-8)

| Medida | Valor |
|---|---|
| Decision coincidente | 8/8 |
| Alternativas P / R / F1 (gold = referencia) | 0.94 / 1.00 / 0.97 (tp=17, gemini=18, gold=17) |
| Alternativa elegida coincidente | 4/4 |
| Estado normalizado: acuerdo / kappa | 8/8 / 1.00 |
| Relaciones P / R / F1 | 1.00 / 1.00 / 1.00 (tp=4, gemini=4, gold=4) |
| Tema, pares del mismo repositorio: acuerdo / kappa | 3/3 / 1.00 |

## 2. Elementos con evidencia (todas las categorias)

Deteccion: P=0.86 R=0.80 F1=0.83 (emparejadas=75, gemini=87, gold=94)

Categoria sobre los emparejados: acuerdo 75/75, kappa = 1.00
Polaridad (argumento y consecuencia): acuerdo 10/16, kappa = 0.46

Matriz de confusion (filas: gold; columnas: Gemini; «sin par» = no emparejada):

| gold \ Gemini | alternativa | argumento | consecuencia | contexto | decision | driver | estado | info_adicional | justificacion | problema | relacion | sin par |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| alternativa | 15 |  |  |  |  |  |  |  |  |  |  | 2 |
| argumento |  | 6 |  |  |  |  |  |  |  |  |  |  |
| consecuencia |  |  | 10 |  |  |  |  |  |  |  |  |  |
| contexto |  |  |  | 8 |  |  |  |  |  |  |  |  |
| decision |  |  |  |  | 8 |  |  |  |  |  |  |  |
| driver |  |  |  |  |  | 3 |  |  |  |  |  |  |
| estado |  |  |  |  |  |  | 5 |  |  |  |  |  |
| info_adicional |  |  |  |  |  |  |  |  |  |  |  | 14 |
| justificacion |  |  |  |  |  |  |  |  | 14 |  |  |  |
| problema |  |  |  |  |  |  |  |  |  | 2 |  | 3 |
| relacion |  |  |  |  |  |  |  |  |  |  | 4 |  |
| sin par | 3 | 3 | 4 |  |  |  |  | 2 |  |  |  | |

Por categoria (deteccion con la categoria del gold; kappa de una categoria frente al resto):

| Categoria | gold | Gemini | P | R | F1 | kappa |
|---|---|---|---|---|---|---|
| alternativa | 17 | 18 | 0.83 | 0.88 | 0.86 | 1.00 |
| argumento | 6 | 9 | 0.67 | 1.00 | 0.80 | 1.00 |
| consecuencia | 10 | 14 | 0.71 | 1.00 | 0.83 | 1.00 |
| contexto | 8 | 8 | 1.00 | 1.00 | 1.00 | 1.00 |
| decision | 8 | 8 | 1.00 | 1.00 | 1.00 | 1.00 |
| driver | 3 | 3 | 1.00 | 1.00 | 1.00 | 1.00 |
| estado | 5 | 5 | 1.00 | 1.00 | 1.00 | 1.00 |
| info_adicional | 14 | 2 | 0.00 | 0.00 | 0.00 | 1.00 |
| justificacion | 14 | 14 | 1.00 | 1.00 | 1.00 | 1.00 |
| problema | 5 | 2 | 1.00 | 0.40 | 0.57 | 1.00 |
| relacion | 4 | 4 | 1.00 | 1.00 | 1.00 | 1.00 |
