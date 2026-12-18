# Skill: leer_banco_preguntas

**Nivel:** 1 · **Aprobación humana:** no

Lee la rúbrica maestra y las preguntas del parcial desde el CSV local
`data/seed/Banco_Preguntas.csv`. Devuelve solo la fila de la rúbrica
solicitada. No busca en internet, no usa conocimiento externo y no inventa
criterios.

## Entrada
- `rubrica_id`: texto no vacío (por ejemplo `Bioquimica`).

## Salida
- `preguntas`, `rubrica_maestra`, `fuente` y `hash` del contenido leído.

## Regla
Si no existe la rúbrica, devuelve error y detén la calificación.
