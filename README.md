# Reto del módulo 3 · LangGraph y autenticación segura

Una CLI transforma la historia `HU-01` en una especificación, un plan aprobado, un módulo FastAPI verificable y un dictamen. La API permite registrar una cuenta, iniciar sesión, consultar el perfil y cerrar sesión. [Criterios de las rúbricas y evidencia](docs/evaluacion.md).

## Ejecutar en Windows

Desde la carpeta del proyecto, con Python 3.14 y PowerShell:

```powershell
py -3.14 -m venv .venv
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements-dev.txt
& $python -m factory start docs/historia.json
```

El primer comando de la fábrica devuelve el plan en `awaiting_approval`. Revisa los pasos y parámetros, copia su `run_id` y elige una decisión explícita. `reject` cierra el hilo sin generar el módulo.

```powershell
$id = 'REEMPLAZA_CON_EL_RUN_ID'
& $python -m factory status $id
& $python -m factory resume $id approve
Get-Content -LiteralPath "salidas/$id/report.json"
Get-Content -LiteralPath "salidas/$id/pytest.log"
```

En Linux o macOS crea el entorno con `python3.14 -m venv .venv` y usa `.venv/bin/python` en los mismos comandos `-m`. La demostración usa resultados estructurados deterministas. Conserva el checkpoint SQLite y los artefactos en `salidas/`.

## Probar la API local

```powershell
$env:M3_JWT_SECRET = & $python -c "from secrets import token_urlsafe; print(token_urlsafe(48))"
$env:M3_AUTH_DB = 'auth.sqlite'
& $python -m uvicorn authapp.api:from_env --factory --host 127.0.0.1 --port 8000
```

Abre `http://127.0.0.1:8000/docs`. Registra una cuenta de prueba e inicia sesión con el mismo usuario. Copia el `access_token` de la respuesta, pégalo en **Authorize** y prueba `/auth/me` y `/auth/logout`. Tras el cierre, la consulta con ese token responde `401`.

| Método y ruta | Resultado esperado |
|---|---|
| `GET /health` | `200` |
| `POST /auth/register` | `201`, ID y nombre de usuario |
| `POST /auth/login` | `200`, JWT de acceso. `429` al superar el límite |
| `GET /auth/me` | `200` con un JWT activo |
| `POST /auth/logout` | `204`, revoca el identificador de esa sesión |

La política de demostración usa un mínimo de 14 caracteres, JWT de 600 segundos y una ventana de 120 segundos con 8 intentos por IP y 5 por cuenta para login. Los límites se aplican de forma transaccional en SQLite. El servicio está diseñado para ejecución local en una sola instancia. Para desplegarlo harían falta TLS, una política de rotación de claves y revisar el origen de la IP ante proxies, la retención de límites y la capacidad del almacén.

## Grafo y verificación

```text
Validación → Analista → Planificador → Aprobación humana
                                         ├─ Rechazo → cierre
                                         └─ Aprobación → Implementador → Tester → Revisor → cierre
```

El supervisor de LangGraph enruta los nodos y controla la aprobación. Los agentes comparten estado tipado y guardan checkpoints en SQLite. El implementador parametriza componentes revisados. El tester selecciona casos de una lista cerrada y ejecuta pruebas de aceptación mantenidas en el proyecto. El candidato incluye código, pruebas y su propio `README.md`. El dictamen combina resultados de prueba y revisión. El registro JSONL guarda eventos de seguridad y decisiones sin datos de credenciales.

```powershell
& $python -m ruff check .
& $python -m ruff format --check .
& $python -m bandit -r authapp factory
& $python -m pip_audit --strict -r requirements.txt
& $python -m pytest --cov=authapp --cov-fail-under=81
```

Con Docker disponible, construye la imagen y vuelve a iniciar una ejecución con el runner aislado:

```powershell
docker build -f Dockerfile.verify -t m3-auth-check:local .
& $python -m factory start docs/historia.json --runner docker
```

Autoriza el nuevo hilo mediante `resume`. Docker monta el candidato en solo lectura, sin red y con recursos limitados. Para usar un modelo remoto, define `ANTHROPIC_API_KEY` y `ANTHROPIC_MODEL` en la sesión y agrega `--provider anthropic` después de `--runner docker`. Esta variante envía historias y datos de planificación al proveedor. Usa únicamente material sintético. GitHub Actions configura la auditoría, cobertura y prueba de aceptación en Docker.

## Archivos principales

| Ruta | Contenido |
|---|---|
| `authapp/` | API, política, primitivas de seguridad y almacenamiento SQLite |
| `factory/` | Grafo, proveedores, contratos, auditoría y verificación |
| `tests/` | Pruebas de autenticación, integración y compuertas de LangGraph |
| `docs/` | Historia, evaluación, prompts y evidencias |
| `.github/workflows/verify.yml` | Compuertas de integración continua |
| `.cursor/`, `.cursorrules` y `CLAUDE.md` | Instrucciones para asistentes de desarrollo |
