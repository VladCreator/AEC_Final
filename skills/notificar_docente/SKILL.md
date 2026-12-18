# Skill: notificar_docente

**Nivel:** 3 · **Aprobación humana:** sí

Escribe un aviso de revisión en el outbox local `data/runtime/outbox/`. No
envía correo ni notificaciones externas. El aviso incluye grupo, fecha,
rúbrica, número de alumnos y un resumen de la analítica, sin respuestas
individuales.

## Reglas
- No usa MCP, Resend ni SMTP.
- Solo escribe después de la aprobación humana.
- No incluye datos personales de alumnos.
