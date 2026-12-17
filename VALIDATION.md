# Registro de validación

Este archivo evita reinterpretar resultados o reutilizar un tramo final después de verlo.
Un resultado positivo aislado no autoriza operaciones reales.

## 2026-09-04 — Línea base de operaciones PRACTICE

- 23 operaciones: 12 ganadas y 11 perdidas.
- Acierto: 52,17%; punto de equilibrio observado: 54,82%.
- PnL: -3,33; profit factor: 0,90; drawdown máximo: 13,62.
- Decisión: estrategias actuales no validadas; REAL bloqueado.

## 2026-09-04 — Velas de 5 minutos

- Cinco activos y 20.000 velas por activo.
- División temporal por activo: 0–60% desarrollo, 60–80% validación,
  80–100% test final sellado.
- Payout conservador evaluado: 0,82.
- Se compararon 27 variantes predefinidas de cuatro familias: giro RSI,
  rechazo de Bollinger, reversión de racha y momentum de tendencia.
- Ninguna variante tuvo esperanza positiva simultánea en desarrollo y validación.
- Decisión: ningún candidato; el test final no se reveló.

## 2026-09-04 — Velas de 15 minutos

- Cinco activos y 20.000 velas por activo.
- Misma división 60/20/20 y mismas 27 variantes.
- Payout conservador evaluado: 0,85; la consulta en vivo mostró 0,85–0,86
  para los OTC seleccionados.
- Ninguna variante tuvo esperanza positiva simultánea en desarrollo y validación.
- Decisión: ningún candidato; el test final no se reveló.

## Regla para el próximo experimento

No se probarán más ajustes sobre estos mismos tramos con el objetivo de rescatar el resultado.
Una hipótesis nueva debe justificarse antes de ejecutarse y usar datos posteriores o activos
no usados para su confirmación. Solo después de pasar desarrollo y validación se permite una
única apertura del test final.

## 2026-09-04 — Modelo logístico regularizado

- Variables fijadas antes de evaluar: separación y pendiente EMA normalizadas por ATR,
  RSI, cuerpo, rango, posición del cierre, retornos rezagados y hora UTC cíclica.
- Se probaron cuatro penalizaciones y cinco umbrales, usando 60% para entrenar y 20%
  para seleccionar. El 20% final no intervino en entrenamiento ni selección.
- En 15 minutos, el mejor modelo con muestra suficiente obtuvo esperanza -0,0045 en
  entrenamiento y +0,0018 en validación; Wilson 95% fue 48,27%, por debajo del equilibrio.
- En 5 minutos, los modelos con validación positiva tuvieron entrenamiento negativo o
  muestras demasiado pequeñas.
- Decisión: ningún modelo elegible; los tests finales de 5 y 15 minutos no se revelaron.

## 2026-12-17 — freedom_v4 en velas M1 nuevas (sin reajuste)

- Datos: M1 de IQ Option desde 2026-10-18 hasta 2026-12-17 (la API no entrega M1 más
  antiguas). 63.061 velas en AUDUSD/EURUSD y unas 87.100-87.350 en cada OTC. Son 15 pares:
  AUDCAD-OTC, AUDUSD, USDJPY-OTC, EURUSD, EURUSD-OTC, GBPUSD-OTC, EURJPY-OTC, NZDUSD-OTC,
  USDCHF-OTC, EURGBP-OTC, GOOGLE-OTC, GOOGLE/MSFT-OTC, ONYXCOINUSD-OTC, SHIBUSD-OTC
  y TRON-OTC.
- Todo el tramo es posterior a la creación de la v4 (2026-10-05): **100% fuera de muestra real**.
- Método: `evaluate_v4.py` usa `run_backtest`/`get_signal` sin cambios. Las órdenes entran
  en la apertura siguiente y un empate cuenta como pérdida. El vencimiento es de 5 velas.
  El punto de equilibrio es 55,56% con payout 0,80 y 54,05% con 0,85.
- Pares de la v4 (AUDCAD-OTC, AUDUSD, USDJPY-OTC): 51 operaciones y 47,06% de acierto.
  Wilson 95%: 34,05%-60,48%. Esperanza a 0,85: -0,129 por operación. PF: 0,76.
  - AUDCAD-OTC: 25 operaciones y 36,0% de acierto. Esperanza: -0,334.
  - AUDUSD: 9 operaciones y 66,7% de acierto. Esperanza: +0,233.
  - USDJPY-OTC: 17 operaciones y 52,9% de acierto. Esperanza: -0,021.
- Los 15 pares: 273 operaciones y 46,15% de acierto. Wilson 95%: 40,33%-52,08%.
  Esperanza a 0,85: -0,146. PF: 0,73. Drawdown: 40,75.
  Incluso el límite superior del intervalo queda por debajo del equilibrio (54,05%).
- Por horas UTC, ningún bloque de 6 horas tiene esperanza positiva sobre todos los pares.
  El mejor es 12-18 (48,1%) y el peor es 06-12 (44,4%).
- Por sesión, OTC entre semana logra 43,3% en 187 operaciones y OTC en fin de semana
  50,0% en 68. El mercado abierto (AUDUSD/EURUSD) logra 61,1%, pero solo con n=18.
- Vencimientos alternativos, solo como análisis (todos los pares): 2 velas 51,7%,
  3 velas 50,6%, 4 velas 49,1% y 5 velas 46,2%. Ninguno alcanza el equilibrio.
- Decisión: **freedom_v4 NO VALIDADA**. Los datos nuevos son suficientes para descartar
  una ventaja de la magnitud necesaria con payout 0,85, porque el IC 95% total queda
  por debajo del equilibrio. No se reajustaron umbrales. REAL sigue bloqueado.
- Hipótesis para una v5 (sin implementar; requieren datos posteriores a 2026-12-17):
  1. Limitar la estrategia a pares de mercado abierto (no OTC). Hoy tiene n=18; hay
     que confirmarlo con más de 200 señales nuevas.
  2. Usar vencimientos más cortos (2 velas), donde el acierto se acerca al 52%. Aún
     así quedaría bajo el equilibrio, salvo que la señal mejore.
  3. Las rupturas de Bollinger con reingreso en M1 OTC parecen ruido o una continuación
     leve. Habría que probar la hipótesis contraria (a favor de la ruptura) como
     experimento separado y predeclarado.

## 2026-12-17 — Búsqueda de v5 (protocolo registrado ANTES de ejecutar)

Esta sección se escribió y se guardó en git antes de escribir o ejecutar `research_v5.py`.
No se añadirán variantes ni se moverán umbrales después de ver resultados.

### Datos y división temporal

- Datos: las mismas M1 de 15 pares (2026-10-18 a 2026-12-17) de la evaluación anterior.
- Cada operación se asigna a un tramo por la fecha UTC de su vela de señal. Los tramos son
  iguales para todos los pares:
  - desarrollo: 2026-10-18 a 2026-11-17;
  - validación: 2026-11-18 a 2026-12-02;
  - test sellado: 2026-12-03 a 2026-12-17.
- Los indicadores se calculan sobre la serie continua y solo usan velas cerradas. Así, el
  calentamiento puede usar velas de un tramo anterior, pero nunca velas futuras.
- Advertencia de contaminación: la evaluación anterior de freedom_v4 ya mostró resultados
  agregados de todo el periodo, que incluye el test. Las variantes 1, 4 y 5 derivan de la v4,
  así que su test no es totalmente virgen.

### Reglas comunes

- Entrada en la apertura de la vela siguiente a la señal. Un empate cuenta como pérdida.
  Cooldown de 5 velas desde la entrada. Se descarta la señal si faltan velas contiguas entre
  la señal y el vencimiento.
- Las variantes 1 a 5 se miden en M1 con vencimientos de 2, 3 y 5 velas. El cooldown y la
  secuencia de operaciones se calculan por separado para cada vencimiento.
- Las variantes 6 y 7 usan velas M5 remuestreadas desde M1, con vencimiento de 1 vela M5 y
  cooldown de 5 velas M5. Solo se usan cubos M5 completos (5 velas M1).
- Grupos fijos:
  - todos (15 pares);
  - mercado abierto: AUDUSD y EURUSD;
  - OTC cripto/acciones: GOOGLE-OTC, GOOGLE-MSFT-OTC, ONYXCOINUSD-OTC, SHIBUSD-OTC y
    TRON-OTC;
  - OTC divisas: los 8 OTC restantes.

### Variantes cerradas

1. **v4 solo mercado abierto:** lógica freedom_v4 sin cambios. Solo pares sin -OTC y entradas
   de lunes a viernes (UTC). Solo aplica el grupo mercado abierto.
2. **Continuación de ruptura:** el setup de la v4 en la vela de ruptura incluye la tendencia
   EMA200, la ruptura del cierre de 0,25-0,60 ATR, RSI10 <= 30 o >= 70 y band walk <= 1.
   Se opera A FAVOR de la ruptura: una ruptura inferior da `put` y una superior, `call`.
   La entrada es en la vela siguiente a la ruptura, sin vela de reingreso.
3. **Rechazo inmediato:** la mecha de la vela perfora la banda (inferior o superior)
   >= 0,25 ATR, el cierre queda dentro de las bandas y la mecha de ese lado mide >= 50% del
   rango. Se opera solo a favor de la tendencia EMA200 con la definición de la v4 (cierre
   del lado de la EMA200, pendiente de 5 velas >= 0,15 ATR y >= 4 de 5 cierres de ese lado).
   El rechazo inferior en tendencia alcista da `call` y el superior en tendencia bajista,
   `put`. Se entra en la vela siguiente. No lleva filtro RSI.
4. **v4 + filtro M5:** v4 sin cambios. Además, el cierre de la última vela M5 cerrada a la
   hora de entrada (cubo con inicio + 300 s <= entrada) debe estar por encima de la EMA50 M5
   para `call` y por debajo para `put`. Si falta ese cubo M5, no se opera.
5. **v4 + filtro de volatilidad:** v4 sin cambios. Solo se opera si el ancho
   (bb_upper14 - bb_lower14) / ATR14 de la vela setup está entre los percentiles 20 y 80.
   Esos percentiles se calculan por par con todas las velas M1 de desarrollo.
6. **trend-v2 en M5:** `trend` sin cambios, con una ventana de 80 velas M5.
7. **support_channel en M5:** `support_channel` sin cambios, con una ventana de 80 velas M5.

### Combinaciones (total = 59)

- Variante 1: 3 vencimientos × 1 grupo = 3.
- Variantes 2 a 5: 4 variantes × 3 vencimientos × 4 grupos = 48.
- Variantes 6 y 7: 2 variantes × 1 vencimiento × 4 grupos = 8.

Con 59 combinaciones y sin corrección, es esperable que alguna parezca positiva por azar
en desarrollo y validación. Por eso se exige el test sellado.

### Criterio

- Un candidato (variante + vencimiento + grupo) pasa la selección si con payout 0,85 tiene
  esperanza > 0 en desarrollo Y en validación, con n >= 60 en desarrollo y n >= 30 en
  validación.
- Entre los que pasan, solo los 2 con mayor límite inferior Wilson 95% del acierto en
  validación se evalúan una única vez en el test sellado. El script no calcula métricas de
  test para ningún otro candidato.
- El test pasa si, con payout 0,85, la esperanza es > 0 con n >= 30.
- Si un candidato pasa el test, se implementa en código (en PRACTICE). Aun así, no autoriza
  REAL ni cambia `IQ_STRATEGY`. Si ninguno pasa, la decisión es "ningún candidato".

## 2026-12-17 — Resultado de la búsqueda v5

- Script: `research_v5.py`, que calcula las señales M1 de forma vectorizada. Para comprobarlo,
  la v4 vectorizada con vencimiento de 5 velas reproduce exactamente las 273 señales de
  `run_backtest` (`evaluate_v4.py`).
- Se probaron 59 combinaciones (variante × vencimiento × grupo). **Ninguna pasa la selección.**
  Ninguna tiene esperanza > 0 en desarrollo y validación a la vez con n >= 60 y n >= 30.
  Por eso **el test sellado no se abrió** para ninguna combinación.
- Las más cercanas (payout 0,85, equilibrio 54,05%):

| combinación | n dev | acierto dev | E dev | n val | acierto val | E val | motivo |
|---|---:|---:|---:|---:|---:|---:|---|
| 4 v4+M5, 2 o 3 velas, OTC cripto/acciones | 43 | 58,14% | +0,076 | 28 | 57,14% | +0,057 | n insuficiente |
| 2 continuación, 5 velas, OTC divisas | 190 | 54,74% | +0,013 | 77 | 44,16% | -0,183 | val negativa |
| 7 support_channel M5, mercado abierto | 71 | 56,34% | +0,042 | 36 | 41,67% | -0,229 | val negativa |
| 6 trend M5, OTC divisas | 72 | 52,78% | -0,024 | 27 | 62,96% | +0,165 | dev negativa, n val |
| 3 rechazo, 5 velas, mercado abierto | 279 | 49,46% | -0,085 | 151 | 54,97% | +0,017 | dev negativa |
| 1 v4 mercado abierto, 5 velas | 9 | 77,78% | +0,439 | 6 | 50,00% | -0,075 | n muy pequeño |

- Las familias con muestra grande quedan claramente bajo el equilibrio. Rechazo inmediato
  logra 48-51% con n ≈ 2.860 en desarrollo y continuación de ruptura, 49-53% con n = 341.
  Una v4 restringida (variantes 1, 4 y 5) deja muy pocas operaciones por mes.
- Decisión: **ningún candidato**. No se implementa ninguna estrategia nueva y no se cambia
  `IQ_STRATEGY`. REAL sigue bloqueado. El tramo de test (2026-12-03 a 2026-12-17) sigue sin
  usarse para estas variantes.

## 2026-12-17 — Ampliación: análisis de ganadoras (variantes 8a y 8b, registrada ANTES de ejecutar)

Oscar pidió ajustar la estrategia con datos de las operaciones ganadoras. Este paso se añade
al mismo protocolo después de conocer los resultados de dev/val de las variantes 1 a 7, y se
registra en git antes de escribir o ejecutar el análisis. Los umbrales salen solo de
desarrollo, con un procedimiento mecánico fijado aquí.

### Muestra

- Las señales de freedom_v4 (setup + confirmación) cuya vela de señal cae en desarrollo, en
  los 15 pares. Cada señal se mide con vencimientos de 2, 3 y 5 velas, con su propio
  cooldown por vencimiento, como en las variantes 1 a 5.
- Los cortes de terciles (p33,3 y p66,7) se calculan con las señales únicas de desarrollo
  (par + hora, sin repetir por vencimiento). El acierto por tercil se calcula juntando las
  operaciones de los tres vencimientos.

### Variables (lista cerrada; "a favor" significa con signo + en la dirección de la operación)

1. `break_atr`: ruptura de la vela setup fuera de la banda, en ATR.
2. `reentry_atr`: reingreso de la confirmación dentro de la banda, en ATR.
3. `setup_rsi_extremity`: |RSI10 setup − 50|.
4. `ema_slope_atr`: pendiente de la EMA200 en 5 velas / ATR, a favor.
5. `bb_width_atr`: (bb_upper14 − bb_lower14) / ATR de la vela setup.
6. `setup_body_ratio`: |cierre − apertura| / rango de la vela setup.
7. `setup_wick_ratio`: mecha del lado de la ruptura / rango de la vela setup (inferior
   para call, superior para put).
8. `ema_distance_atr`: (cierre setup − EMA200) / ATR, a favor.
9. `utc_hour`: hora UTC de la entrada.
10. `is_otc`: OTC frente a mercado abierto (dos grupos, no terciles).
11. `prior_move_atr`: (cierre setup − cierre 5 velas antes) / ATR, a favor.

### Regla para construir los filtros

- La diferencia de una variable es el mejor acierto por tercil (o grupo) menos el peor.
  Las variables se ordenan por esa diferencia. Un empate se resuelve por el orden de la lista.
- El filtro de una variable **excluye su peor tercil** (o su peor grupo, si es `is_otc`).
  No se usa "solo el mejor tercil", porque dejaría n < 60 en desarrollo.
- **8a** = v4 + filtro de la variable nº 1.
- **8b** = v4 + filtros de las variables nº 1 y nº 2.
- Ambas se evalúan con vencimientos de 2, 3 y 5 velas y en los 4 grupos fijos: son
  24 combinaciones más. **Total: 59 + 24 = 83 combinaciones.**
- Se aplica el mismo criterio de selección (E > 0 a payout 0,85 en desarrollo y validación,
  con n >= 60 y n >= 30). Los 2 mejores por Wilson en validación entre las 83 combinaciones
  van al test sellado una sola vez, con el criterio de test ya declarado. Las variantes 1 a 7
  ya no tienen candidatos. Por tanto, los finalistas solo pueden salir de 8a/8b.
- Si 8a/8b no pasan, se dirá tal cual. No se moverán umbrales ni se cambiará la regla.

## 2026-12-17 — Resultado del análisis de ganadoras (8a/8b)

- Desarrollo: 130 señales v4 únicas, que dan 390 operaciones (2+3+5 velas).
- Acierto por tercil (T1 = valores bajos, T3 = altos; operaciones de los tres vencimientos),
  ordenado por diferencia:

| variable | media ganadoras | media perdedoras | cortes p33/p67 | T1 n / acierto | T2 n / acierto | T3 n / acierto | dif. |
|---|---:|---:|---|---:|---:|---:|---:|
| is_otc (abierto / OTC) | 0,891 | 0,970 | — | 27 / 77,8% (abierto) | 363 / 47,1% (OTC) | — | 30,7% |
| prior_move_atr | -2,370 | -2,610 | -2,834 / -2,095 | 132 / 41,7% | 129 / 44,2% | 129 / 62,0% | 20,3% |
| ema_slope_atr | 0,279 | 0,294 | 0,203 / 0,284 | 132 / 59,1% | 129 / 38,8% | 129 / 49,6% | 20,3% |
| setup_rsi_extremity | 23,50 | 23,26 | 21,60 / 23,86 | 132 / 49,2% | 129 / 40,3% | 129 / 58,1% | 17,8% |
| utc_hour | 12,79 | 12,04 | 9 / 16 | 135 / 50,4% | 126 / 41,3% | 129 / 55,8% | 14,5% |
| ema_distance_atr | 3,992 | 4,235 | 2,545 / 3,993 | 132 / 55,3% | 129 / 41,9% | 129 / 50,4% | 13,4% |
| setup_wick_ratio | 0,078 | 0,101 | 0,027 / 0,091 | 132 / 54,5% | 129 / 50,4% | 129 / 42,6% | 11,9% |
| break_atr | 0,376 | 0,374 | 0,312 / 0,414 | 132 / 44,7% | 129 / 55,8% | 129 / 47,3% | 11,1% |
| bb_width_atr | 3,994 | 4,013 | 3,436 / 4,273 | 132 / 50,8% | 129 / 44,2% | 129 / 52,7% | 8,5% |
| reentry_atr | 0,532 | 0,538 | 0,330 / 0,631 | 132 / 49,2% | 129 / 53,5% | 129 / 45,0% | 8,5% |
| setup_body_ratio | 0,844 | 0,829 | 0,786 / 0,917 | 132 / 46,2% | 129 / 51,9% | 129 / 49,6% | 5,7% |

- Con unas 130 operaciones por tercil, el IC 95% de cada acierto mide unos ±8,5 puntos.
  Casi todas las diferencias entre terciles caben en el ruido de 11 comparaciones.
- Reglas mecánicas resultantes:
  - 8a: excluir OTC, es decir, solo mercado abierto (equivale a la variante 1);
  - 8b: excluir OTC y el T1 de `prior_move_atr` (caída previa más fuerte que -2,834 ATR a
    favor).
- Resultado (payout 0,85):
  - 8a: n=9 en desarrollo (77,8%, E +0,439) y n=6 en validación (50,0% con 5 velas;
    33,3% con 2 o 3 velas).
  - 8b: n=8 en desarrollo (75,0%) y n=4 en validación (25-50%).
  - En los grupos OTC, n=0 por construcción.
  - **Ninguna combinación 8a/8b pasa**: no llegan a n >= 60 en desarrollo y la esperanza
    en validación es negativa en todas.
- Total probado: **83 combinaciones**. Ninguna pasa desarrollo y validación. El test sellado
  sigue sin abrirse.
- Decisión: **ningún candidato**. No se mueven umbrales para rescatar 8a/8b. La gran
  diferencia de `is_otc` sale de solo 27 operaciones en mercado abierto (9 señales) y no se
  sostuvo en validación.
