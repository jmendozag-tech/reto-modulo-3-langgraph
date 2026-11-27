# API de autenticación generada

Desde esta carpeta y con las dependencias del proyecto instaladas, define `M3_JWT_SECRET` con una clave aleatoria de al menos 32 bytes.

```text
python -m uvicorn authapp.api:from_env --factory --host 127.0.0.1
python -m pytest tests/auth --cov=authapp --cov-fail-under=81
```

Usa `/docs` para registrar una cuenta, iniciar sesión con JWT, consultar el perfil y revocar la sesión.

La política del plan exige 14 caracteres como mínimo, JWT de 600 segundos y límites de 8 por IP y 5 por cuenta por ventana de 120 segundos.

Casos de aceptación: login, revocation, invalid_input, expired_token, throttle, audit.
