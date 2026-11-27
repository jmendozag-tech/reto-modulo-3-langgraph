# Correspondencia con las rúbricas

El reto usa la historia sintética [HU-01](historia.json). Esta matriz vincula el plan y la rúbrica de **Construcción de Sistemas Agénticos** con el formato y la rúbrica de **Pruebas Automatizadas y Aseguramiento de la Calidad** de la plataforma.

## Construcción de Sistemas Agénticos

| Criterio | Implementación y evidencia |
|---|---|
| Arquitectura multiagente · 25% | Analista, planificador, implementador, tester y revisor en [`factory/graph.py`](../factory/graph.py). Contexto, archivos y ejemplos por perfil en [Prompts](prompts.md). |
| LangGraph · 25% | Supervisor, rutas condicionales, estado compartido, checkpoint SQLite e interrupción humana. El [plan inicial](evidencia/pausa.json) quedó en `awaiting_approval` y el mismo hilo se reanudó con una decisión explícita. |
| Flujo de principio a fin · 20% | Especificación, plan, código, pruebas, README del candidato y revisión. El [dictamen](evidencia/report.json) registró `ready`, con [manifiesto de código](evidencia/manifest.json) y [salida de las pruebas del candidato](evidencia/pytest.log). |
| Seguridad · 20% | Esquemas estrictos, límite de entrada, mensajes por rol, verificación de la política aprobada, manifiesto y registro sin secretos. Pruebas de rechazo, política alterada, archivos ajenos y dictamen condicionado a las pruebas. [Registro de auditoría](evidencia/audit.jsonl) y [configuración del contenedor](../Dockerfile.verify). |
| Código y documentación · 10% | Docstrings, [README](../README.md), [historial de cambios](../CHANGELOG.md), [reglas](../CLAUDE.md), [prompts](prompts.md) y evidencia reproducible. |

## Pruebas Automatizadas y Aseguramiento de la Calidad

| Criterio | Implementación y evidencia |
|---|---|
| Configuración de asistentes | Codex durante el desarrollo. Reglas versionadas para [Cursor](../.cursor/rules/auth.mdc) y [Copilot](../.github/copilot-instructions.md), con convenciones compartidas y [exclusiones de contexto para Cursor](../.cursorignore). |
| Autenticación | [Contratos y API](../authapp/api.py), [Argon2id y JWT](../authapp/security.py), revocación y límites transaccionales [en SQLite](../authapp/store.py). |
| QA automatizada | Pruebas de funciones, API, flujos y fallos en [`tests/`](../tests/). La [evidencia local](evidencia/resumen.json) detalla pruebas, cobertura y análisis. |
| CI/CD con gates | [Config. de GitHub Actions](../.github/workflows/verify.yml) con Ruff, Bandit, pip-audit, pytest, cobertura mínima de 81% y ejecución del candidato en Docker. |
| Documentación y repositorio | [Instrucciones de uso](../README.md), [decisiones y prompts](prompts.md), [repositorio público](https://github.com/jmendozag-tech/reto-modulo-3-langgraph) e informe de entrega en la plantilla del Tec. |

## Alcance de la verificación

La ejecución local de evidencia usó Python 3.14 y el proveedor determinista. El cliente conectado se probó con respuestas simuladas y Docker mediante inspección automatizada de los parámetros de aislamiento. Las ejecuciones remotas y la prueba aislada en Docker se consultan en [GitHub Actions](https://github.com/jmendozag-tech/reto-modulo-3-langgraph/actions). Quedan pendientes una llamada a Anthropic y sesiones de Cursor y Copilot.

La aprobación humana y las pruebas mantenidas en el repositorio fueron los controles decisivos. El enfoque de plantillas restringe el proyecto a una familia concreta de módulos y reduce el contenido que un modelo puede producir. La seguridad operativa dependerá de validar el aislamiento en el entorno de CI y de configurar correctamente el servicio en el entorno de despliegue.

## Referencias técnicas

- Persistencia e interrupción con aprobación humana. [Persistencia en LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence) · [Interrupciones en LangGraph](https://docs.langchain.com/oss/python/langgraph/interrupts)
- Verificación de JWT y uso de Argon2. [Guía de FastAPI](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/)
- Opciones de aislamiento del ejecutor. [Referencia de Docker](https://docs.docker.com/reference/cli/docker/container/run/)
- API de mensajes y respuesta estructurada del adaptador. [API de Anthropic](https://platform.claude.com/docs/en/api/messages)
