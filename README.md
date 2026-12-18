# AEC Local - Docente Libre · U5

Agente evaluador de Ciencias que corre **totalmente local en ejecución**
(offline-capable): modelo, datos, herramientas, registro y auditoría viven en el
Mac. No usa Gemini, Google Sheets, Resend, LangSmith ni un servidor de modelos.
La red solo se usó en la preparación para descargar dependencias y pesos.

- **Modelo:** Qwen3-4B-Instruct-2507 · OpenVINO IR INT4 · Apache 2.0
- **Runtime:** OpenVINO GenAI embebido · **dispositivo CPU**
- **Máquina probada:** Mac mini Apple M4, 16 GB unificados, macOS 26.6.2
- **Estado:** piloto local controlado con datos sintéticos. No sustituye la
  calificación final de la docente.

## Enlaces de entrega

- **Video U5:** [Video en Google Drive](https://drive.google.com/drive/folders/1kYP_Xt7LEQh9mwy6ZISmoxvC_XHpwZot?usp=sharing).
- **Reporte U5:** se entrega en LMS; no se versiona en el repositorio. Se usa la estructura del Reporte U4 porque el `Formato_Reporte_U5` no está disponible.
- **Repositorio:** [AEC_Final](https://github.com/VladCreator/AEC_Final)

El enlace del repositorio y el del video deben ir en la portada del reporte y en la descripción del video.

## Qué hace

1. Valida el payload contra la lista oficial **antes** de llamar al modelo.
2. Lee la rúbrica maestra de un CSV local.
3. Califica 15 respuestas (3 alumnos x 5 ejercicios) con el modelo local.
4. Suma con una herramienta determinista (no con el modelo).
5. Detecta patrones de error del grupo.
6. Pide aprobación humana antes de registrar la calificación preliminar y antes
   de escribir un aviso local.
7. Deja un log de auditoría JSONL con hash encadenado.

No asigna la nota final, no contacta alumnos, no usa conocimiento externo y no
abre un servidor de modelo.

## Arquitectura

![Arquitectura local](evidence/U5/figuras/fig_arquitectura.png)

El evaluador local, las herramientas deterministas, el planificador, la
aprobación humana, SQLite/outbox y la auditoría viven en el Mac. La salida
externa queda bloqueada por la guardia de salida.

El panel opcional `aec-panel` escucha **solo** en `127.0.0.1:8765`, es de solo
lectura y no participa en la inferencia.

## Requisitos

- macOS ARM64 es el entorno probado (Apple M4, 16 GB). No se ha probado en otros
  equipos.
- Python 3.12.
- ~2.3 GB de disco para el modelo INT4 (el modelo original FP16 ocupa ~8 GB
  durante la conversión).
- No se requiere llave de API. El repo no contiene modelos, `.env`, llaves ni
  logs de runtime.

## Instalación desde cero

Requiere **Python 3.12**. Verifica:

```bash
python3 --version
# Si no es 3.12, exporta la ruta de tu Python 3.12:
# export PATH="/ruta/de/python3.12/bin:$PATH"
```

En este Mac de grabación el Python 3.12 está en
`.python/cpython-3.12.16-macos-aarch64-none/bin/python3.12` y no está en PATH por
defecto. La `.venv` de la raíz es la de U4: usa **`.venv_u5`** para U5 (o
`.venv_runtime` si ya está instalado).

Si vienes de U4, su `.env` puede contener `GEMINI`, Google, LangSmith o Resend.
No lo uses para U5 y no lo publiques: guárdalo aparte y parte de `env_example`.

```bash
python3 -m venv .venv_u5
source .venv_u5/bin/activate
pip install -r requirements.txt
pip install -e .
cp env_example .env
```

## Modelo

Los pesos no se versionan. Se descargan con una revisión fijada y se convierten.
Para esta preparación se necesita el herramental de conversión, que no forma
parte del runtime limpio:

```bash
pip install -r requirements-u5-dev.txt
```

Después de convertir, el agente solo necesita `requirements.txt`; `optimum`,
`transformers` y `torch` no se usan en ejecución.

```bash
python scripts/u5/descargar_modelo.py \
  --repo Qwen/Qwen3-4B-Instruct-2507 \
  --revision cdbee75f17c01a7cc42f958dc650907174af0554 \
  --dest models/qwen3-4b-instruct-2507-fp16 \
  --cache-dir .cache/hf \
  --model-card-manifest evidence/U5/modelo_qwen3_4b_descarga.json

scripts/u5/convertir_modelo.sh
```

El resultado es `models/qwen3-4b-instruct-2507-int4-ov/`. Si el repo vive en un
volumen externo lento, copia esa carpeta al disco interno y exporta
`AEC_MODELO_RUTA=/ruta/interna/qwen3-4b-instruct-2507-int4-ov` antes de grabar.
Eso evita que el primer hash y el arranque dependan de la velocidad del USB.

El comando que muestra el video es equivalente al que imprime
`scripts/u5/convertir_modelo.sh`:

```bash
optimum-cli export openvino \
  --model models/qwen3-4b-instruct-2507-fp16 \
  --task text-generation-with-past \
  --weight-format int4 --group-size 128 --ratio 1.0 --sym \
  models/qwen3-4b-instruct-2507-int4-ov
```

La conversión deja 2.286 GB. El hash del peso final debe coincidir con
`config/policy.yaml`:

```text
22d6fffb4bd998613697b5d8594ff59a2d96af516b3015d48a988c47ce7aa7b0  openvino_model.bin
```

Si usas otra ruta, exporta `AEC_MODELO_RUTA`. El agente no carga un modelo cuyo
SHA-256 no coincida con la política. La primera verificación recorre los
2.3 GB del peso; después se usa una caché local validada por tamaño y mtime.
`aec-local verificar --rehash` fuerza una lectura completa.

## Arranque

```bash
aec-local verificar
aec-local demo
```

`aec-local demo` abre el **menú del docente**:

1. Calificar a todos los alumnos (20) y aprobar uno por uno.
2. Revisar clases aceptadas: clases -> alumnos -> pregunta, respuesta, puntajes y retroalimentación del agente.
3. Estado, integridad y auditoría.
0. Salir.

La opción 1 usa el grupo completo y el modo por alumno; pide la fecha del parcial
y avisa si ya existe esa clase (el registro no se sobrescribe). La opción 2 es de
consulta; permite registrar una decisión del docente (conforme / requiere
revisión) en la auditoría, sin modificar la calificación append-only. La opción 3
muestra política, modelo, auditoría, clases aceptadas, avisos y panel local.

Para una corrida directa (video o automatización) se pueden pasar argumentos o
usar `--directo`. El flujo directo califica, detecta patrones, propone registrar
y pide aprobación humana antes de escribir. La respuesta se escribe con `sí`;
cualquier otra cosa rechaza.

La validación del docente ocurre **en esa pausa, en la terminal, antes de la
escritura**. En modo grupo la aprobación lista los 15 ejercicios; en modo por
alumno lista los 5 de cada alumno. No uses `--decision aprobar` mientras grabas:
ese parámetro salta la revisión y es solo para pruebas automáticas. Después de
aprobar aparece la tabla final, que es confirmación, no la revisión. El panel
`aec-panel` es de solo consulta de lo ya registrado; no aprueba. La
“justificación” de la rúbrica es un puntaje de 0 a 3. Además, para los ejercicios
con total **menor a 7**, una llamada separada al modelo agrega un texto de
retroalimentación de hasta 200 palabras; no modifica los puntajes. El texto puede
contener errores: el docente lo revisa como ayuda, no como verdad. Se puede
desactivar con `--sin-retroalimentacion`. La calificación queda en
`data/runtime/aec.sqlite` y la auditoría en
`data/runtime/auditoria/events.jsonl`. El aviso se guarda en
`data/runtime/outbox/`.

Para automatizar una corrida de prueba:

```bash
aec-local demo --decision aprobar
```

En el video se usa la pregunta interactiva, no `--decision`.

![Menú y revisión](evidence/U5/figuras/fig_menu.png)

### Revisar una clase aceptada

La opción 2 del menú lista las clases registradas y permite recorrer
**grupo -> alumno -> ejercicio**. Muestra la pregunta, la respuesta original del
alumno, los puntajes Por criterio y la retroalimentación del agente cuando existe.
El docente puede registrar una decisión (`conforme` o `requiere_revision`) con
comentario; queda en la auditoría y no altera el registro. La base guarda las
respuestas y preguntas al registrar; los registros anteriores se completan desde
los armazones locales de `data/ejemplos/` cuando es posible.

### Grupo completo por alumno

El modo `auto` usa una sola llamada para el piloto de 15 respuestas y **califica
alumno por alumno** cuando hay más de 15 respuestas (por ejemplo, los 20 alumnos
del grupo completo). En ese modo muestra avance antes y después de cada alumno,
pide aprobación por alumno si se solicitó registrar y al final escribe una fila
de grupo con los alumnos aprobados.

```bash
aec-local demo --payload data/ejemplos/payload_grupo_completo.json
# o forzar en el piloto:
aec-local demo --modo alumno
```

El registro grupal conserva solo a los alumnos aprobados; las decisiones por
alumno quedan en la auditoría. Para 20 alumnos son 20 llamadas cortas en lugar de
una sola llamada larga. Evaluado con 3 alumnos reales, el modo por alumno dio
15/15 filas, 10/15 exactas, 11/15 categorías y MAE 1.0 (una sola corrida). El
proceso usa ~9-10 GB de RAM: cierra apps pesadas antes de grabar. El modo
`grupo` sigue disponible con `--modo grupo`. La retroalimentación de los
ejercicios con menos de 7 agregó 114 s en el piloto (10 textos) y elevó la
corrida total a 277.87 s; por eso existe `--sin-retroalimentacion`.

### Demostración de dos corridas (online + red restringida)

```bash
python scripts/u5/demo_dos_corridas.py
```

Carga el modelo una sola vez; ejecuta la tarea normal, pide apagar Wi-Fi/Ethernet
y repite la misma tarea con el mismo payload. La segunda corrida demuestra que
el proceso no necesita red y que el registro es idempotente.

### Panel local de auditoría

```bash
aec-panel
# http://127.0.0.1:8765
```

El panel es de solo lectura. En otra terminal:

```bash
scripts/u5/auditar_red.sh
aec-local red-test
```

## Pruebas

```bash
python -m unittest discover -s tests -v
```

La suite cubre datos, política, skills, almacenamiento append-only, auditoría
encadenada, guardia de red, cálculo determinista, agente con modelo falso,
aprobación/rechazo y reintentos. No requiere red.

## Evidencia de calidad

Con el conjunto sintético de 15 respuestas (3 alumnos x 5 ejercicios):

| Métrica | Resultado |
|---|---:|
| Filas evaluadas | 15/15 |
| JSON schema válido | Sí |
| Orden correcta > parcial > incorrecta | Sí |
| Promedio correctas / parciales / incorrectas | 10.0 / 4.2 / 1.4 |
| Error absoluto medio vs referencia del autor | 1.07 |
| Exactitud de categoría | 10/15 |

La referencia es sintética y del autor; **no** es una validación con docente
real. La calidad es suficiente para una propuesta preliminar con revisión
humana, no para una nota final. La comparación FP16 y la decisión de compresión
están en [HARDWARE_PLAN.md](HARDWARE_PLAN.md).

## Capturas de evidencia

Las figuras se renderizaron desde los logs reales. En el video se muestran las
mismas pantallas en terminal y monitor de recursos.

![Salida humanizada](evidence/U5/figuras/fig_demo.png)

![Red y auditoría](evidence/U5/figuras/fig_red.png)

![INT4 vs FP16](evidence/U5/figuras/fig_benchmark.png)

## Límites conocidos

- El piloto es de 3 alumnos x 5 ejercicios. El flujo del grupo completo de 20 se
  validó con aprobación automática de prueba (100 respuestas, 13 llamadas de
  retroalimentación, 26m11s, RSS 8.41 GB); la aprobación interactiva se demostró
  con 3. No hubo validación docente real ni corridas concurrentes.
- La latencia en CPU es de ~60 s para las 15 respuestas; en dos corridas
  consecutivas del mismo proceso midió 74 s (fría) y 53 s (caliente). Se
  documenta y no se oculta.
- La calidad del 4B no equivale a la de un docente; la calificación es
  preliminar.
- El único modelo probado es Qwen3-4B-Instruct-2507 INT4. FP16 fue más rápido
  en esta CPU, pero usa ~12 GB de RSS y pesa 3.3 veces más.
- No hay cómputo confidencial (TEE) ni auditoría externa.
- El repo no incluye el video; la grabación y los enlaces de entrega quedan
  pendientes.

## Paquete y verificación

- Release: [dist/aec-local-u5-0.1.0.zip](dist/aec-local-u5-0.1.0.zip)
- SHA-256: ver `SHA256SUMS` (el archivo de sumas se actualiza con cada release).
- Instalación verificada en carpeta limpia con modelo fuera del paquete: 22 tests,
  demo correcta, hash del modelo coincidente. Log en `evidence/U5/clean_install.log`.

## Seguridad y soberanía

- Política bloqueada/ajustable: [config/policy.yaml](config/policy.yaml) y
  [config/policy.lock](config/policy.lock).
- Skills validadas por hash: [skills/skills.lock](skills/skills.lock).
- Auditoría: `data/runtime/auditoria/events.jsonl` (ignorado por git).
- Revisión de soberanía y decisión de liberación:
  [SOVEREIGNTY.md](SOVEREIGNTY.md).
- SBOM: [sbom.cdx.json](sbom.cdx.json).

## Estructura

```text
src/aec_local/          Agente, modelo, política, skills, auditoría, red, panel
config/                 policy.yaml + policy.lock
skills/                 Seis skills con manifiesto y skills.lock
data/seed/              Banco_Preguntas y Lista_Oficial sintéticos
data/ejemplos/          Payloads sintéticos (piloto y grupo completo)
data/gold_u5/           Referencia sintética de 15 respuestas
scripts/u5/             Descarga, conversión, benchmarks, demo y auditoría
tests/                  22 pruebas sin red
HARDWARE_PLAN.md        Hardware, modelo, memoria, hipótesis y FP16/INT4
SOVEREIGNTY.md          Cuatro frentes, decisión de liberación y límites
evidence/U5/            Benchmark, perfil de máquina, hashes y evidencia
```

## Créditos y licencia

Proyecto de Vladimir Pérez para AI for Future Workforce (Intel) · Unidad 5.
Parte de la estructura de la Unidad 4 (AEC) se conservó como línea base; el
runtime U5 es local. Código bajo MIT ([LICENSE](LICENSE)); modelo Qwen3-4B bajo
Apache 2.0; avisos en [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
