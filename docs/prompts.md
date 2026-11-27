# Prompts y decisiones del desarrollo

Los prompts literales por rol y el mensaje de endurecimiento están en `factory/providers.py`. Se valida el objeto de respuesta con los esquemas de `factory/contracts.py`. El proveedor conectado recibe solamente los datos que necesita el nodo y debe invocar una sola herramienta declarativa, `submit_result`.

| Rol | Contexto y archivos para reproducir | Ejemplo de salida |
|---|---|---|
| Analista | `Story` y `@docs/historia.json`. Extrae el comportamiento y los criterios de aceptación. | `Spec` con `login` y los otros cinco casos |
| Planificador | `Spec` y `@factory/contracts.py`. Ordena tareas y propone parámetros conservadores. | `Plan` con `token_ttl: 600`, sujeto a aprobación humana |
| Implementador | `Policy` aprobada y `@authapp/policy.py`. Traduce parámetros validados a código. | `MIN_PASSWORD = 14` y API generada |
| Tester | IDs de `Spec` y `@tests/auth/test_auth.py`. Cubre los seis criterios con casos conocidos. | `Suite` y resultado de pytest |
| Revisor | `passed`, los IDs ejecutados y los nombres de `@docs/evidencia/manifest.json`. | `Review` con `approved: true` si se cumplen las compuertas |

Las referencias `@` sirven para cargar contexto al reproducir el trabajo en el editor. La orquestación de la CLI suministra los datos indicados a cada nodo de forma explícita.

El mensaje de sistema establece el rol, identifica la entrada como contenido no confiable y limita la respuesta a un contrato. El modelo carece de herramientas ejecutables. La aplicación comprueba tipos, rangos, lista de ensayos, coincidencia con el plan, tamaño e integridad antes de habilitar la prueba. Los patrones de entrada son una medida adicional con alcance limitado.

El desarrollo se realizó con asistencia de Codex. La bitácora técnica sigue esta secuencia:

1. Se tradujeron las dos rúbricas a requisitos y se definió HU-01.
2. Se implementó la API con esquemas y pruebas de aceptación independientes.
3. Se conectaron los cinco roles, el checkpoint y la aprobación. La variante de demostración permite probar los mismos contratos con un proveedor determinista.
4. Se probaron rutas normales y negativas y se preparó el informe con los resultados observados.

Los archivos de reglas están preparados para Cursor, Claude Code y Copilot. La ejecución local de evidencia usó Codex para desarrollar y el proveedor determinista para verificar el grafo.
