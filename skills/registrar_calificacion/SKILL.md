# Skill: registrar_calificacion

**Nivel:** 3 · **Aprobación humana:** sí

Agrega una fila a la tabla local `calificaciones` de SQLite. Solo se ejecuta
después de que la persona muestra el resumen y aprueba. La tabla es
append-only: el código no modifica ni borra filas ya escritas. Es idempotente
por grupo, fecha y rúbrica.

## Reglas
- No escribe si el payload no fue validado.
- No escribe si se rechaza la aprobación.
- No envía datos a la red.
