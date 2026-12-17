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
