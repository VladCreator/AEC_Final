# Skill: calificar_respuestas

**Nivel:** 1 · **Aprobación humana:** no

Califica cada respuesta del payload con el modelo local y la rúbrica maestra:
Procedimiento 0-4, Resultado 0-3, Justificación 0-3. El modelo no suma; solo
asigna puntajes por criterio. La entrada y la salida usan los ids `ALU-XXX-En`.

## Reglas
- Contexto cerrado: solo rúbrica y respuestas del payload.
- No inventa alumnos, ejercicios ni respuestas.
- Si una respuesta está vacía o es ambigua, devuelve error para esa respuesta.
- El resultado es una propuesta preliminar; la persona revisora decide.

## Salida
- Una evaluación por cada respuesta recibida, sin omitir ninguna.
