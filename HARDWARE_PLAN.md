# HARDWARE_PLAN — AEC Local U5

## 1. Resumen

El AEC Local corre en un **Mac mini Apple M4 con 16 GB de memoria unificada**.
El modelo elegido es **Qwen3-4B-Instruct-2507**, convertido a **OpenVINO IR
INT4** y cargado **embebido con OpenVINO GenAI** en el proceso de Python. El
dispositivo declarado es **CPU**. No se usa GPU, NPU, OVMS, nube ni servidor de
modelos.

Afirmación operativa: **totalmente local en ejecución (offline-capable)**. La
red solo se usa en la preparación para descargar dependencias y pesos; el
runtime no la necesita. No se afirma «100 % privado».

## 2. Máquina medida

| Componente | Valor |
|---|---|
| Modelo | Mac mini `Mac16,10` |
| SoC | Apple M4 |
| CPU | 10 núcleos: 4 Performance + 6 Efficiency |
| GPU | 10 núcleos, Metal 4 |
| Neural Engine | presente en la máquina (1 cluster ANE detectado en `ioreg`); no es dispositivo de OpenVINO en macOS |
| Memoria | 16 GB unificados (17 179 869 184 bytes) |
| Disco libre al medir | ~84 GB |
| SO | macOS 26.6.2, ARM64 |
| Python | 3.12.16 |
| OpenVINO | 2026.5.1 |
| OpenVINO GenAI | 2026.5.1.0 |

Perfil reproducible: `scripts/u5/perfil_maquina.py` → `evidence/U5/perfil_maquina.json`.

**Hallazgo que cambia el diseño:** `ov.Core().available_devices == ['CPU']`.
Aunque la máquina tiene GPU y Neural Engine, OpenVINO solo expone el CPU. Por
eso el agente se diseña para CPU, no para acelerar en GPU. OVMS no se usa:
OpenVINO Model Server no tiene build nativo para macOS ARM en la documentación
consultada (macOS se documenta con CPU x86_64). OpenVINO GenAI embebido sí tiene
paquete ARM64 y evita abrir un puerto de modelo.

## 3. Sistema actual y sistema propuesto

| | U4 | U5 |
|---|---|---|
| Modelo | Gemini 3.1 Flash Lite en la nube | Qwen3-4B-Instruct-2507 INT4 local |
| Runtime | SDK de Google | OpenVINO GenAI embebido |
| Dispositivo | Servidores de Google | CPU Apple M4 |
| Datos | Google Sheets | CSV + SQLite locales |
| Registro | Google Sheets | SQLite append-only |
| Aviso | Resend MCP | Outbox local |
| Trazas | LangSmith | JSONL local encadenado |
| Red | Necesaria | Bloqueada por guardia + prueba con red restringida |

## 4. Modelo y licencia

- **Model card:** https://huggingface.co/Qwen/Qwen3-4B-Instruct-2507
- **Revisión de pesos original:** `cdbee75f17c01a7cc42f958dc650907174af0554`
- **Arquitectura:** 4.0 B parámetros, 36 capas, GQA con 32 cabezas Q / 8 KV,
  contexto nativo 262 144; se limita a 8 192 tokens para acotar el KV cache.
- **Licencia:** Apache 2.0.
- **Cómo se cargó:** embebido con OpenVINO GenAI (`LLMPipeline`, dispositivo
  `CPU`). No se usa OVMS ni un endpoint HTTP de inferencia.
- **Por qué:** es el modelo más pequeño probado que produce el contrato JSON
  completo, ordena correctamente las respuestas y no requiere nube. Se descartó
  Qwen2.5-1.5B (fallo documentado en el reporte final) y no se necesita 7B para el piloto.

### 4.1 Conversión

El modelo se convierte desde los pesos originales descargados de Hugging Face,
no desde un modelo ya cuantizado por terceros. Comando reproducible:

```bash
optimum-cli export openvino \
  --model models/qwen3-4b-instruct-2507-fp16 \
  --task text-generation-with-past \
  --weight-format int4 \
  --group-size 128 \
  --ratio 1.0 \
  --sym \
  models/qwen3-4b-instruct-2507-int4-ov
```

Resultado de la conversión local:

| Estado | Tamaño |
|---|---:|
| Pesos originales FP16 (13 archivos) | 8.06 GB |
| OpenVINO IR INT4 final (12 archivos) | 2.286 GB |
| SHA-256 de `openvino_model.bin` | `22d6fffb4bd998613697b5d8594ff59a2d96af516b3015d48a988c47ce7aa7b0` |

El repo **no** contiene los pesos: los descarga `scripts/u5/descargar_modelo.py`
con la revisión fijada y los convierte `scripts/u5/convertir_modelo.sh`. El
manifiesto de archivos y hashes está en `evidence/U5/modelo_propio_SHA256SUMS.txt`.
El primer arranque recorre el peso para verificar el SHA-256; después se usa una
caché local (tamaño + mtime). `aec-local verificar --rehash` fuerza el recorrido
completo. Esto evita que cada arranque lea 2.3 GB de un disco externo.

## 5. Memoria

El modelo INT4 pesa 2.286 GB en disco. La memoria de trabajo medida (RSS pico
del proceso durante la calificación de 15 respuestas) fue **9.69 GB**, que
incluye pesos, KV cache, tokenizador y buffers del runtime. Es más de lo que
sugiere solo el peso porque OpenVINO reserva buffers y el proceso carga el
tokenizador; se reporta el valor medido, no el teórico.

| Caso | Pesos | KV cache FP16 a 8k | RSS pico observado | Cabe en 16 GB |
|---|---:|---:|---:|---|
| Qwen2.5-1.5B INT4 f16 | 0.94 GB | — | 6.52 GB (con salida corrupta) | Sí, pero se descarta |
| Qwen2.5-1.5B INT4 f32 | 0.94 GB | — | 8.48 GB | Sí, lento |
| **Qwen3-4B INT4 (final)** | **2.286 GB** | **~1.2 GB** | **9.69 GB** | **Sí, con ~6 GB de margen** |
| Qwen3-4B FP16 (comparación) | 7.5 GB | ~1.2 GB | **11.96 GB** | Sí, pero con solo ~4 GB de margen |
| Qwen3-4B FP16 con SO y apps | 7.5 GB | ~1.2 GB | — | Riesgo de presión de memoria |

La estimación de KV es `2 × 36 capas × 8 KV × 128 head_dim × 2 bytes × 8192
tokens ≈ 1.2 GB`. El RSS pico incluye todo el proceso.

## 6. Latencia y uso medidos

Ambiente: OpenVINO 2026.5.1, CPU Apple M4, hilos automáticos, 15 respuestas, salida
estructurada de 15 filas `[índice, procedimiento, resultado, justificación]`.

| Medición | Valor |
|---|---:|
| Carga del modelo (benchmark) | 20.14 s |
| TTFT (incluye precalentamiento/compilación) | 26.63 s |
| TPOT | 172.26 ms/token |
| Throughput | 5.81 tokens/s |
| Generación de 15 respuestas | 59.62 s |
| RSS pico | 9.69 GB |
| Tokens de entrada | 1 038 |
| Tokens generados | 193 |

Comparación con la conversión FP16 del mismo modelo, mismo prompt, mismo
conjunto y mismo equipo:

| Medición | INT4 (elegido) | FP16 (referencia) |
|---|---:|---:|
| Peso en disco | 2.286 GB | 7.5 GB |
| Carga del modelo | 20.14 s | 34.32 s |
| TTFT | 26.63 s | 10.33 s |
| TPOT | 172.26 ms | 131.49 ms |
| Throughput | 5.81 tok/s | 7.60 tok/s |
| Generación de 15 respuestas | 59.62 s | 35.46 s |
| RSS pico | 9.69 GB | 11.96 GB |
| Esquema válido | 15/15 | 15/15 |
| Exactitud de total | 8/15 | 8/15 |
| Exactitud de categoría | 10/15 | 11/15 |
| Error absoluto medio | 1.07 | 1.07 |
| Orden correcta > parcial > incorrecta | Sí | Sí |

En esta CPU, **INT4 no fue más rápido que FP16**; pesa 3.3 veces menos y usa
2.27 GB menos de RSS, pero la dequantización del CPU encarece la generación.
Se elige INT4 por el margen de memoria y el tamaño del modelo, no por velocidad.
La latencia se documenta como limitación, tal como pide la rúbrica.

Prueba de dos corridas en el mismo proceso (`demo_dos_corridas.py`):

| Corrida | Evaluador | Planificador | Pipeline total |
|---|---:|---:|---:|
| 1 (fría) | 67.47 s | 6.11 s | 73.70 s |
| 2 (caliente) | 46.55 s | 6.55 s | 53.14 s |

La segunda corrida reutiliza el modelo compilado. El tiempo de aprobación humana
se mide por separado y no se mezcla con el pipeline. En otras corridas el
pipeline estuvo entre 65 y 74 s la primera vez y entre 44 y 53 s la segunda. Las
cifras son de esta máquina; no se prometen en otros equipos.

## 7. Hipótesis y pérdida por compresión

**Hipótesis:** «INT4 permite cargar un modelo de 4B en 16 GB, reduce el RSS al
menos 35 % y la latencia al menos 20 %, conservando el orden correcta > parcial
> incorrecta y sin aumentar el MAE en más de 1 punto frente a FP16».

**Resultado de la hipótesis:** se cumple la carga y el orden; **no se cumple**
la reducción de latencia. El RSS baja 19.0 % (11.96 → 9.69 GB), no 35 %. El MAE
es idéntico (1.07) y la categoría baja de 11/15 a 10/15. La hipótesis de
velocidad se rechaza con evidencia; se mantiene INT4 por memoria y tamaño.

Resultado de calidad con el conjunto sintético de 15 respuestas:

| Métrica | INT4 (modelo final) |
|---|---:|
| Respuestas evaluadas | 15/15 |
| Esquema JSON válido | Sí (15 filas) |
| Exactitud de total (reference del autor) | 8/15 |
| Exactitud de categoría | 10/15 |
| Error absoluto medio | 1.07 puntos |
| Promedio correctas | 10.0 |
| Promedio parciales | 4.2 |
| Promedio incorrectas | 1.4 |
| Orden correcta > parcial > incorrecta | Sí |

La comparación se midió con el mismo comando y el mismo conjunto. El objetivo
no es afirmar que INT4 es idéntico: es documentar qué se pierde. El modelo
separa correctas de incorrectas, pero no coincide con la referencia en todas
las respuestas; por eso la calificación es **preliminar** y la revisión humana
es obligatoria. La referencia de 15 respuestas es del autor, no una validación
con docente real; esa validación queda como limitación.

## 8. Opción en la nube si no cupiera

16 GB alcanzan para Qwen3-4B INT4 en el piloto; por eso no se usa nube. Si se
necesitara un modelo de 14B o contexto de 32k, la opción condicional sería una
VM Linux x86_64 con 32 GB, OpenVINO/OVMS y el mismo IR INT4, acceso TLS y
volumen cifrado, sin retención. En ese caso la afirmación cambiaría de
«totalmente local» a «híbrida» y habría que declarar que las respuestas salen
del equipo. No se activa en esta entrega.

## 9. Conclusión

La máquina puede ejecutar el AEC Local de forma reproducible con CPU y 16 GB.
El cuello de botella es la latencia de generación en CPU, no la memoria. Se
elige el modelo más pequeño que completa el piloto (4B INT4); se documenta que
la calidad es preliminar y que la revisión humana es parte del diseño. FP16 es
más rápido en esta CPU, pero consume más memoria y pesa 3.3 veces más; se
descarta para conservar el margen de 16 GB y la portabilidad del paquete.
