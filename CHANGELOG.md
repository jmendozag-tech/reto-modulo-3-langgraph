# Registro de cambios

## 1.0.0 · 27 de noviembre de 2026

- Incorporó autenticación FastAPI con esquemas estrictos, Argon2id, JWT revocables y límites por IP y cuenta.
- Implementó cinco roles coordinados por LangGraph, estado compartido, checkpoints SQLite y aprobación humana.
- Restringió la emisión a plantillas verificables, añadió un runner en Docker y registró decisiones de seguridad en JSONL.
- Añadió pruebas, compuertas de integración continua, reglas para asistentes y evidencia de ejecución local.
