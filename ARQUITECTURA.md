# Arquitectura, Estructura y Funcionamiento — S.P.D (Sistema de Parte Digital)

Documento de referencia técnica del proyecto **S.P.D (Sistema de Parte Digital)** integrado con la API REST de GLPI.

---

## 1. Visión General

**S.P.D** es una aplicación web escrita en **Python (Flask + Gunicorn)** —*no utiliza Streamlit ni base de datos local*— pensada para que el equipo técnico complete partes de servicio en campo o laboratorio desde el celular o la computadora, capture las firmas manuscritas del técnico y del cliente en pantalla completa y genere un PDF A4 adjuntado directamente al ticket de GLPI.

### Principios de diseño
- **100 % Stateless:** No posee base de datos propia ni almacena archivos de tickets en disco. Toda la persistencia vive en GLPI (`Ticket`, `Document`, `Document_Item`, `ITILFollowup`, `TicketTask` y campos adicionales del plugin `Fields`).
- **Seguridad delegada en GLPI:** Cada técnico inicia sesión con sus credenciales reales de GLPI. La aplicación nunca guarda contraseñas; mantiene únicamente el `Session-Token` de GLPI dentro de una cookie de sesión firmada con `SECRET_KEY`.
- **Generación en memoria:** Tanto el recorte/validación de firmas (Pillow) como la generación del PDF A4 (ReportLab) ocurren íntegramente en memoria RAM (`io.BytesIO`).
- **Interfaz adaptable (Modo Claro / Oscuro):** Selector de tema en la barra superior con persistencia en `localStorage` y paleta inspirada en GLPI Auror.

---

## 2. Estructura del Proyecto

```text
SDP-GLPI/
├── static/                      # Recursos estáticos servidos por Flask (/static/*)
│   ├── app.css                  # Estilos responsive estilo GLPI (tema claro y oscuro)
│   ├── firma.js                 # Lógica client-side (pad táctil fullscreen, equipos extra, emails, botones Ahora)
│   ├── favicon.ico / .png       # Icono de pestaña e ícono táctil móvil
│   ├── icon.png                 # Icono de aplicación
│   ├── logo.png                 # Logo usado en el encabezado del PDF A4
│   ├── logo_nav.png             # Logo optimizado para la barra superior oscura
│   ├── logo_spd.png             # Isologo S.P.D
│   └── partners.png             # Grilla 2×4 a color de partners (2150×500 px) incrustada en el PDF
├── templates/                   # Vistas HTML Jinja2 renderizadas por Flask
│   ├── base.html                # Layout base, barra superior S.P.D, selector de tema, flashes y footer
│   ├── login.html               # Pantalla de ingreso con usuario/clave de GLPI
│   ├── tickets.html             # Listado "Mis tickets" asignados y buscador directo por Nº de ticket
│   ├── ticket.html              # Formulario completo del parte técnico + resumen de ticket + modal de firma
│   └── error.html               # Página de error amigable (400, 404, 413, 502)
├── tests/                       # Suite de pruebas automatizadas (no se empaqueta en la imagen Docker)
│   ├── mock_glpi.py             # Servidor Flask simulando la API REST de GLPI en el puerto 9001
│   ├── test_flujo.py            # Prueba end-to-end (login, borrador en Pendiente, firma, PDF, tareas)
│   └── test_movil.py            # Prueba Playwright emulando pantalla táctil móvil (390×760)
├── .dockerignore                # Excluye archivos innecesarios o sensibles al construir la imagen Docker
├── .env.example                 # Plantilla documentada de variables de entorno
├── .gitignore                   # Evita versionar secretos (.env), cachés y ZIPs
├── actualizar.sh                # Script auxiliar para reconstruir y recrear contenedor en servidor Linux
├── app.py                       # Aplicación Flask completa: cliente GLPI, Fields, PDF, rutas y correo SMTP
├── ARQUITECTURA.md              # Este documento (excluido explícitamente en .dockerignore)
├── CHANGELOG.md                 # Registro histórico de cambios y versiones
├── docker-compose.yml           # Orquestación local/servidor en puerto 8090 -> 8000 con volúmenes ro
├── Dockerfile                   # Construcción de imagen Python 3.12-slim + Gunicorn (UID 1000)
├── pytest.ini                   # Configuración de descubrimiento y salida de pruebas para pytest
├── README.md                    # Guía rápida de instalación, configuración y resolución de problemas
└── requirements.txt             # Dependencias Python mínimas de ejecución (flask, requests, reportlab, pillow, gunicorn, tzdata)
```

---

## 3. Cómo Funciona Internamente

### 3.1. Configuración al arrancar (`app.py`)
1. La función `env(name, default, required)` lee las variables de entorno limpiando espacios y comillas envolventes.
2. `GLPI_URL` se normaliza automáticamente: si termina en `/` o le falta `/apirest.php`, la app agrega `/apirest.php` para evitar errores 404 HTML contra el frontend web de GLPI.
3. Carga `LOGO_PATH`, `PARTNERS_PATH` y codifica `static/logo_nav.png` en Base64 (`LOGO_NAV_B64`) dentro de `app.jinja_env.globals` para garantizar que el logo de la barra superior cargue sin peticiones adicionales.

### 3.2. Autenticación, Sesión y Protección CSRF
- **`GET/POST /login`:** Envía las credenciales mediante HTTP Basic Auth al endpoint `initSession` de GLPI junto con el header `App-Token`. Si GLPI autentica correctamente, la app guarda `glpi_token`, `uid` y `user_name` en la cookie de sesión firmada (`SESSION_COOKIE_HTTPONLY=True`, `SameSite="Lax"`, duración 10 horas).
- **Decorador `@login_required`:** Protege `/`, `/abrir`, `/ticket/<int:tid>` y `/ticket/<int:tid>/firmar`. Si falta sesión, redirige a `/login`. Si GLPI devuelve HTTP `401`, el manejador `@app.errorhandler(GlpiError)` limpia la sesión y solicita reingreso.
- **Protección CSRF (`check_csrf`):** Antes de cada `POST`, compara con `secrets.compare_digest` el token oculto enviado en el formulario contra `session["csrf"]`.

### 3.3. Subida de PDF compatible con Perfil Técnico (`upload_ticket_pdf`)
Para evitar errores `ERROR_GLPI_ADD` cuando el técnico no posee permisos globales en *Gestión > Documentos*, la app aplica una secuencia escalonada:
1. Envío estándar `POST Document` + `POST Document_Item`.
2. Si GLPI rechaza con 400/403, alinea la entidad activa (`POST changeActiveEntities`) y reintenta pasando `itemtype: "Ticket"`, `items_id` y `tickets_id` dentro de `uploadManifest`.
3. Si persiste la restricción sobre `Document`, adjunta el PDF directamente a través de `POST ITILFollowup` (`multipart/form-data` con `_filename` y `filename[0]`), utilizando el permiso estándar de seguimiento del técnico.
4. Opcionalmente, si está definida la variable `GLPI_UPLOAD_USER_TOKEN`, puede utilizar un token de servicio de respaldo exclusivamente para registrar el documento.

### 3.4. Sincronización con el Plugin Fields de GLPI (`sync_glpi_plugin_fields`)
Tanto al guardar en **Pendiente** como al **Firmar**, la función `sync_glpi_plugin_fields()` toma los hitos **Comienzo**, **Reinicio** y **Finalizacion** cargados en la planilla (formato `YYYY-MM-DD HH:MM:00`) y actualiza el contenedor de campos adicionales del ticket en GLPI:
- Descubre automáticamente el endpoint `PluginFieldsTicket*` y los nombres internos de columna consultando `listSearchOptions/Ticket` (y `PluginFieldsContainer` / `PluginFieldsField` como respaldo), o utilizando las variables opcionales `GLPI_FIELDS_*`.
- Si ya existe registro para ese ticket realiza `PUT`, y si no existe realiza `POST`.

### 3.5. Captura de Firmas, Tiempos y Generación del PDF A4
- **Firmas (`firma.js` + `parse_signature`):** Panel táctil a pantalla completa con `PointerEvents`, recorte automático en Pillow al bounding box del trazo + 12 px de margen y aplanado sobre fondo blanco.
- **Tiempos (`worked_minutes`):** Suma los tramos `Comienzo -> Pendiente`, `Reinicio -> Pendiente` y `Reinicio -> Finalizado`.
- **PDF (`build_pdf`):** Dibuja una planilla A4 (`210 × 297 mm`) en memoria con soporte multi-equipo, salto automático a hoja 2 en textos largos, tabla de tiempos, grilla `static/partners.png` (`30..180 mm`) y envío opcional por correo SMTP (`send_parte_email`).

### 3.6. Monitoreo de Salud
- **`GET /healthz`:** Responde HTTP `200` con texto plano `"ok"`, utilizado por el `HEALTHCHECK` de Docker.

---

## 4. Despliegue y Rol del `.dockerignore`

### 4.1. ¿Por qué existe `.dockerignore` y qué excluye?
Al ejecutar `docker build`, Docker envía todo el directorio como *build context* al daemon antes de ejecutar `Dockerfile`. Un `.dockerignore` estricto garantiza imágenes más livianas, builds más rápidos y cero filtración de credenciales.

Archivos y carpetas excluidos explícitamente en `.dockerignore`:
- **Este documento y demás documentación:** `ARQUITECTURA.md`, `README.md`, `CHANGELOG.md`, `*.md`, `docs/`.
- **Control de versiones y CI/CD:** `.git/`, `.gitignore`, `.gitattributes`, `.github/`.
- **Configuración local y secretos:** `.env`, `.env.*`, `.env.example`.
- **Orquestación e infraestructura externa:** `k8s/`, `docker-compose.yml`, `docker-compose.*.yml`, `Dockerfile`, `.dockerignore`, `actualizar.sh`.
- **Pruebas y artefactos temporales:** `tests/`, `pytest.ini`, `.pytest_cache/`, `mock_out/`, `shots/`, `.coverage`, `htmlcov/`.
- **Cachés Python, entornos y empaquetados:** `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `env/`, `*.zip`, `*.tar.gz`, `*.bak`, `.vscode/`, `.idea/`.

### 4.2. Ejecución con Docker Compose
Escucha en el puerto `8090` del host hacia `8000` del contenedor, inyecta `.env` y monta `./app.py`, `./templates` y `./static` en modo solo lectura (`:ro`):
```bash
docker compose up -d --build --force-recreate
```

---

## 5. Pruebas Automatizadas (`tests/` y `pytest.ini`)

El proyecto incluye una suite sin dependencia de un GLPI real usando `tests/mock_glpi.py`:
- **`tests/test_flujo.py`:** Valida redirección sin login, rechazo de claves erróneas, precarga del ticket, guardado de borrador en *Pendiente*, generación real de PDF A4, cálculo de minutos descontando pausas y salto automático a hoja 2.
- **`tests/test_movil.py`:** Valida con Playwright (viewport táctil `390×760`) la apertura del panel a pantalla completa, bloqueo de scroll, rotación horizontal y guardado sin errores de JavaScript.
