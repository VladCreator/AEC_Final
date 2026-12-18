# SOVEREIGNTY — AEC Local U5

## 1. Decisión de liberación

**Decisión:** liberar `aec-local 0.1.0` como **piloto local controlado para
evaluación académica con datos sintéticos**. **No se libera** para calificar
notas reales de estudiantes en producción.

La diferencia entre ambas decisiones es deliberada:

- Para el piloto hay evidencia de ejecución local, modelo fijado por hash,
  política sellada, skills validadas, auditoría encadenada, red bloqueada y
  pruebas reproducibles.
- Para producción no hay evidencia suficiente: la calidad del modelo local no
  fue validada por una docente real, la referencia de 15 respuestas es sintética
  y del autor, no hay evaluación de impacto con datos reales, y el equipo tiene
  un único punto de fallo (el Mac).

La decisión se basa en **evidencia y no en confianza**. El detalle está en las
secciones 3 y 6. La parte que sigue dependiendo de confianza se declara en la
sección 9.

## 2. Cuatro frentes de soberanía

| Frente | Qué controla el AEC | Qué no controla | Evidencia |
|---|---|---|---|
| Datos | Respuestas, calificaciones, auditoría y outbox viven en el Mac; los datos de entrada son sintéticos | Copias de seguridad del Mac, sincronizaciones del sistema operativo | `data/runtime/`, `audit.json`, política de red |
| Modelo | Pesos descargados con revisión fijada, convertidos localmente y fijados por SHA-256; licencia Apache 2.0 conocida | El entrenamiento, los sesgos ni la evaluación original del modelo | `HARDWARE_PLAN.md`, `evidence/U5/modelo_propio_SHA256SUMS.txt` |
| Infraestructura | CPU local, OpenVINO, sin nube ni servidor de modelo; salida externa bloqueada | Firmware/drivers de Apple, Secure Enclave, telemetría del SO | `scripts/u5/auditar_red.sh`, `aec-local red-test` |
| Talento | README, runbook, pruebas, skills y política permiten que otra persona lo opere | Dependencia de una sola persona que sepa mantenerlo | `README.md`, tests, reporte final |

**Lectura crítica:** un modelo local es necesario pero no suficiente para la
soberanía. OpenVINO puede intentar telemetría, los pesos tienen proveedor y
licencia, el sistema operativo es de Apple y la calificación final sigue siendo
una decisión humana. El AEC controla el lugar de ejecución y la evidencia; no
controla toda la cadena de suministro.

## 3. Qué sale de la máquina

| Momento | Qué sale | Control |
|---|---|---|
| Preparación | Consulta a PyPI y Hugging Face, IP y user-agent | Es una descarga; no hay datos de alumnos. El modelo y las dependencias no se versionan. |
| Preparación | OpenVINO telemetry si no se desactiva | `OPENVINO_TELEMETRY_OPTOUT=1`; el runtime lo fija antes de importar. |
| Ejecución | Nada. El modelo, los datos, las herramientas, SQLite y la auditoría son locales | Guardia de salida que deniega DNS/TCP fuera de loopback; `aec-local red-test` |
| Panel | HTTP a `127.0.0.1:8765` | Solo loopback y solo lectura; no se expone en `0.0.0.0` |
| Plan B cloud | Si se usara, saldrían respuestas y calificaciones | No se activa; cambiaría la afirmación a «híbrida» |
| SO | Analítica de macOS, iCloud, actualizaciones | Fuera del control del agente; se declara como límite |

Evidencia del guardia:

```text
AEC Local · prueba de red · run_id=red-test-1
guardia activa: True
  DNS example.com: bloqueado (PermissionError)
  TCP 1.1.1.1:443: bloqueado (PermissionError)
```

El log queda en `data/runtime/auditoria/events.jsonl` con eventos
`egress_denied`. La guardia es de aplicación, no un firewall del sistema; la
prueba de red restringida de la demo (Wi-Fi/Ethernet apagados) es la evidencia
del sistema operativo.

## 4. Inventario de activos

| Activo | Ubicación | Quién lo modifica | Si se expone o desaparece |
|---|---|---|---|
| Pesos Qwen3-4B INT4 | `models/qwen3-4b-instruct-2507-int4-ov/` (no versionado) | `scripts/u5/descargar_modelo.py` y `convertir_modelo.sh` | Se re-descarga y re-convierte; el hash detecta alteraciones |
| Banco y lista | `data/seed/*.csv` | Docente/versionado | Validación previa al modelo; nunca llega un ALU desconocido |
| Calificaciones | `data/runtime/aec.sqlite` | Solo por `Almacen.registrar` (append-only) | Triggers impiden UPDATE/DELETE; se puede leer |
| Auditoría | `data/runtime/auditoria/events.jsonl` | Solo por `Auditoria.evento` | Hash encadenado permite detectar alteraciones |
| Avisos | `data/runtime/outbox/` | Solo con aprobación | No hay correo externo; se puede borrar el aviso local |
| Skills | `skills/<nombre>/SKILL.md` + manifiesto | Solo tras re-sellar `skills.lock` | Se valida hash, nivel y política; una skill alterada no carga |
| Política | `config/policy.yaml` + `policy.lock` | Cambio bloqueado exige re-sellar | El agente no carga si el sello no coincide |
| Código | `src/aec_local/` | Repositorio | Cualquier cambio de comportamiento debe pasar tests |

## 5. Controles implementados

1. **Modelo fijado por SHA-256.** `ModeloLocal` compara el hash de
   `openvino_model.bin` con el de la política antes de cargar. Si no coincide, no
   arranca. El primer arranque lee el peso; los siguientes usan una caché local
   validada por tamaño y mtime (`--rehash` fuerza). Hash final: `22d6fffb4bd998613697b5d8594ff59a2d96af516b3015d48a988c47ce7aa7b0`.
2. **Política sellada.** Sección `bloqueado` en `config/policy.yaml` con
   `config/policy.lock` (`afe79c5a77be138e74e8939b9fcc67fe6dee0a2d0460247a35611e9ba5b56d0b`).
   Lista blanca, niveles 1/3, límites por corrida y una sola destinataria.
3. **Skills validadas.** Seis skills; la carga comprueba nombre, versión, nivel,
   bandera de aprobación, hash de instrucciones y hash del manifiesto contra
   `skills/skills.lock`. La skill de registro y la de aviso son nivel 3.
4. **Aprobación humana.** `registrar_calificacion` y `notificar_docente` se
   escalan; el código no escribe hasta recibir una aprobación explícita.
   Rechazar deja la base sin cambios.
5. **Append-only.** `calificaciones` tiene triggers que abortan UPDATE y DELETE.
   La idempotencia por `(grupo, fecha_parcial, rubrica_id)` evita duplicados.
6. **Guardia de salida.** `socket.getaddrinfo`, `connect`, `connect_ex`, `sendto`
   y `create_connection` deniegan destinos fuera de loopback y lo registran.
7. **Telemetría y descargas.** `OPENVINO_TELEMETRY_OPTOUT=1`, `HF_HUB_OFFLINE=1`
   y `HF_HUB_DISABLE_TELEMETRY=1`; no hay Google, Resend, MCP ni LangSmith en el
   runtime.
8. **Auditoría encadenada.** Cada evento incluye `seq`, `prev_hash` y `hash`;
   `Auditoria.verificar_cadena` detecta una línea alterada. Contiene ids, scores
   y decisiones, no el texto de las respuestas.
9. **Aprobación y revisión de resultados.** La calificación es preliminar; la
   docente firma. El agente no contacta alumnos.
10. **Paquete y SBOM.** Se verifica el zip/wheel en un entorno limpio y se
    publica el inventario de componentes; ver sección 8.

## 6. Matriz de riesgos

| Riesgo | Cómo se ve | Control | Evidencia |
|---|---|---|---|
| Salida del modelo inválida o incompleta | JSON roto, filas faltantes, ids inventados | JSON Schema, cardinalidad exacta, filas con índice, validación y reintento | reporte final; 15/15 filas en benchmark |
| Fuga por red o telemetría | OpenVINO o una librería intenta salir | Guardia de salida, opt-out, prueba DNS/TCP | `red-test`; eventos `egress_denied` |
| Acción sin aprobación | El modelo propone registrar o avisar sin intervención | Política de nivel 3 + aprobación explícita | tests de aprobación/rechazo; audit |
| Alumno no registrado | Llega ALU-999 | Validación antes del modelo | tests de payload; `validation_lista` |
| Inyección de prompt | Una respuesta pide ignorar la rúbrica o escribir | Contexto cerrado, sin herramientas de red, aprobación humana, política | Política y auditoría; no hay herramienta de envío externo |
| Sesgo/severidad del modelo | El modelo puntúa distinto a la docente | Revisión humana del 100 %; métricas de calidad y limitación declarada | benchmark de 15 respuestas |
| Dependencia de hardware | El agente solo corre en este Mac | Documentar CPU/16 GB; plan B cloud condicional | `HARDWARE_PLAN.md` |
| Paquete con secretos | Se publica `.env`, modelo o log | `.gitignore`, revisión de archivos, sin modelos/llaves | checklist de entrega |
| Licencia | Uso no permitido del modelo | Apache 2.0 revisada; avisos de terceros | `THIRD_PARTY_NOTICES.md` |

## 7. Mitigación con antes y después

**Riesgo:** el modelo local puede devolver una salida incompleta o en un formato
incorrecto.

- **Antes:** prompt libre, o JSON Schema sin cardinalidad fija. En el primer
  caso generó 600 tokens y JSON inválido; en el segundo devolvió solo 3 filas de
  15 y repitió patrones.
- **Después:** salida estructurada con `minItems=15`, validación del número de
  filas, índices 1..15 y verificación de cobertura. Resultado: 15/15 filas,
  JSON válido, sin ids inventados.
- **Mismos casos:** las mismas 15 respuestas sintéticas.

Evidencia: `evidence/U5/bench_qwen3_4b_preint4_compacto_libre.json` (fallo) y
`evidence/U5/bench_final_qwen3_4b_filas15.json` (15/15 con el modelo final).

## 8. Paquete, SBOM y verificación

El empaquetado elegido es **zip del repositorio** (código, configuración, skills,
datos de ejemplo, tests y documentación; sin modelos, sin `.env`, sin bases de
datos de runtime). El README explica cómo descargar y convertir el modelo. El
paquete se instala en una carpeta limpia, se ejecutan las pruebas y el demo, y se
compara el SHA-256 del archivo con `SHA256SUMS`.

- SBOM: `sbom.cdx.json`.
- Paquete: `dist/aec-local-u5-0.1.0.zip`.
- Sumas del paquete: `SHA256SUMS` (raíz del repositorio).
- Instalación limpia: ver `README.md` y la evidencia de entrega.
- Los pesos se verifican con `evidence/U5/modelo_propio_SHA256SUMS.txt` y con el
  hash de la política.

La verificación del paquete es parte de la entrega; el hash no se toma de la
confianza en el nombre del archivo.

## 9. ISO/IEC 42001 y límites

El AEC se alinea con el marco de gestión de ISO/IEC 42001, sin afirmar
certificación. La norma certifica la gestión de la IA, no la calidad del modelo
ni la veracidad de la calificación.

| Requisito práctico | Evidencia en el AEC |
|---|---|
| Política de IA | `config/policy.yaml`, `SOVEREIGNTY.md` |
| Roles y responsabilidades | README/runbook; docente firma; operador local |
| Inventario | SBOM, model card, `HARDWARE_PLAN`, inventario de activos |
| Riesgos e impacto | Matriz de riesgos y benchmark sintético |
| Auditoría interna | Suite de 22 tests, reporte final, revisión de red |
| Revisión por la dirección | Decisión de liberación de este documento |
| Mejora continua | Fallos F1–F4 y ajustes registrados |

**Lo que impide liberar a producción real:** falta validación con una docente y
con datos reales; el gold set es del autor; no hay evaluación de impacto formal
ni auditoría externa; el Mac es un único punto de fallo; no hay cómputo
confidencial (TEE) en uso; la latencia en CPU y la cobertura del examen son
limitadas. Esas no son razones para ocultar el piloto: son razones para no
llamarlo producción.

## 10. Dos aprendizajes y una limitación

1. **Local no significa soberano.** OpenVINO se instala con telemetría opt-in
   por defecto y el flujo de preparación descarga pesos de Hugging Face. La
   soberanía se gana cuando se apaga la telemetría, se fija la revisión, se
   verifica el hash y se demuestra que el runtime no sale. La prueba `red-test`
   bloqueó DNS y TCP externos; el log quedó encadenado.
2. **El formato de salida importa tanto como el modelo.** El prompt libre
   produjo 600 tokens y JSON inválido; una matriz sin índices repitió un patrón.
   La matriz indexada, con cardinalidad obligatoria y validación, completó las 15
   filas y dejó el pipeline en 74 s la primera corrida y 53 s la segunda,
   manteniendo el orden correcta > parcial > incorrecta.
3. **Limitación:** el modelo 4B es útil como preliminar, pero no es sustituto de
   la docente. La referencia de 15 respuestas es sintética y del autor; no hubo
   validación con una docente real. La decisión de liberación es por eso de
   piloto controlado, no de producción.
