# Arquitectura, Estructura y Funcionamiento — S.P.D (Sistema de Parte Digital)

Documento de referencia técnica del proyecto **S.P.D (Sistema de Parte Digital)** integrado con la API REST de GLPI.

---

## 1. Visión General

**S.P.D** es una aplicación web escrita en **Python (Flask + Gunicorn)** —*no utiliza Streamlit ni base de datos local*— pensada para que el equipo técnico complete partes de servicio en campo o laboratorio desde el celular o la computadora, capture las firmas manuscritas del técnico y del cliente en pantalla completa y genere un PDF A4 oficial adjuntado directamente al ticket de GLPI.

### Principios de diseño
- **100 % Stateless:** No posee base de datos propia ni almacena archivos de tickets en disco. Toda la persistencia vive en GLPI (`Ticket`, `Document`, `Document_Item`, `ITILFollowup` y `TicketTask`).
- **Seguridad delegada en GLPI:** Cada técnico inicia sesión con sus credenciales reales de GLPI. La aplicación nunca guarda contraseñas; mantiene únicamente el `Session-Token` de GLPI dentro de una cookie de sesión firmada con `SECRET_KEY`.
- **Generación en memoria:** Tanto el recorte/validación de firmas (Pillow) como la generación del PDF A4 (ReportLab) ocurren íntegramente en memoria RAM (`io.BytesIO`).
- **Despliegue dual:** Mismo código y mismo `Dockerfile` reutilizables tanto en servidores con **Docker Compose** como en clústeres de **Kubernetes** (`k8s/`).

---

## 2. Estructura del Proyecto

```text
SDP-GLPI/
├── .github/
│   └── workflows/
│       └── docker-publish.yml   # Pipeline CI/CD para compilar y publicar imagen en GHCR (ghcr.io)
├── k8s/                         # Manifiestos declarativos para despliegue en Kubernetes
│   ├── 00-namespace.yaml        # Namespace aislado 'spd'
│   ├── 01-secret.yaml.example   # Plantilla de secretos (SECRET_KEY, GLPI_APP_TOKEN, SMTP_PASSWORD)
│   ├── 02-configmap.yaml        # Variables de entorno públicas (GLPI_URL, empresa, SMTP host, TZ)
│   ├── 03-deployment.yaml       # 2 réplicas, securityContext UID 1000, probes en /healthz
│   ├── 04-service.yaml          # Servicio ClusterIP interno (puerto 80 -> 8000)
│   ├── 05-ingress.yaml          # Regla Ingress HTTP/HTTPS para exponer el dominio
│   └── kustomization.yaml       # Orquestador Kustomize (kubectl apply -k k8s/)
├── static/                      # Recursos estáticos servidos por Flask (/static/*)
│   ├── app.css                  # Hoja de estilos responsive estilo GLPI + estilos de firma/modal
│   ├── firma.js                 # Lógica client-side (pad táctil fullscreen, equipos extra, emails, botones Ahora)
│   ├── favicon.ico / .png       # Icono de pestaña e ícono táctil móvil
│   ├── icon.png                 # Icono institucional
│   ├── logo.png                 # Logo Systems Corp usado en el encabezado del PDF A4
│   ├── logo_nav.png             # Logo blanco/naranja optimizado para la barra superior oscura
│   ├── logo_spd.png             # Isologo S.P.D
│   └── partners.png             # Grilla 2×4 a color de partners oficiales (2150×500 px) incrustada en el PDF
├── templates/                   # Vistas HTML Jinja2 renderizadas por Flask
│   ├── base.html                # Layout base, barra superior S.P.D, mensajes flash y footer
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
├── .gitignore                   # Evita versionar secretos (.env, 01-secret.yaml), cachés y ZIPs
├── actualizar.sh                # Script auxiliar para reconstruir y recrear contenedor en servidor Linux
├── app.py                       # Aplicación Flask completa: cliente GLPI, validaciones, PDF, rutas y correo SMTP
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
2. `GLPI_URL` se normaliza automáticamente: si termina en `/` o le falta `/apirest.php`, la app agrega `/apirest.php` (y corrige `/api.php` si fuese necesario) para evitar errores 404 HTML contra el frontend web de GLPI.
3. Carga `LOGO_PATH`, `PARTNERS_PATH` y codifica `static/logo_nav.png` en Base64 (`LOGO_NAV_B64`) dentro de `app.jinja_env.globals` para garantizar que el logo de la barra superior cargue sin peticiones adicionales.

### 3.2. Autenticación, Sesión y Protección CSRF
- **`GET/POST /login`:** Envía las credenciales mediante HTTP Basic Auth al endpoint `initSession` de GLPI junto con el header `App-Token`. Si GLPI autentica correctamente, la app guarda `glpi_token`, `uid` y `user_name` en la cookie de sesión firmada (`SESSION_COOKIE_HTTPONLY=True`, `SameSite="Lax"`, duración 10 horas).
- **Decorador `@login_required`:** Protege `/` , `/abrir`, `/ticket/<int:tid>` y `/ticket/<int:tid>/firmar`. Si falta sesión, redirige a `/login`. Si GLPI devuelve HTTP `401`, el manejador `@app.errorhandler(GlpiError)` limpia la sesión y solicita reingreso.
- **Protección CSRF (`check_csrf`):** Antes de cada `POST`, compara con `secrets.compare_digest` el token oculto enviado en el formulario contra `session["csrf"]`.
- **`POST /logout`:** Invoca `killSession` en GLPI y limpia la cookie de sesión.

### 3.3. Listado y Apertura de Tickets
- **`GET /` (`home`):** Consulta `search/Ticket` filtrando tickets asignados al técnico conectado (`uid`) cuyo estado no sea cerrado (`notold`), ordenados por ID descendente (hasta 30 resultados).
- **`GET /abrir`:** Permite ingresar cualquier número de ticket manualmente y redirige a `/ticket/<tid>`.
- **`GET /ticket/<int:tid>` (`load_ticket`):**
  1. Obtiene el ticket (`Ticket/{tid}`), la entidad (`Entity/{entities_id}`), la ubicación (`Location/{locations_id}`) y los solicitantes (`Ticket/{tid}/Ticket_User` + `User/{uid}` + `User/{uid}/UserEmail`).
  2. Extrae automáticamente direcciones de correo electrónico válidas desde el perfil del usuario solicitante, su nombre/asunto y la descripción del ticket para precargar o sugerir destinatarios.
  3. `extract_ticket_context()` convierte el HTML de GLPI (`html_to_clean_text`) en texto limpio resumido para mostrarlo en el desplegable *"Resumen del contexto del ticket"*.
  4. `load_ticket_saved_parte()` inspecciona los seguimientos (`ITILFollowup`) buscando una marca oculta codificada en Base64: `[PARTE_DATA:...:END_PARTE_DATA]`. Si existe un borrador guardado previamente (en *Pendiente* o firmado), restaura todos los campos del formulario (equipos, falla, notas, tarea, tiempos, correos).

### 3.4. Captura de Firmas en Pantalla y Validación (`firma.js` + `parse_signature`)
- En el navegador (`static/firma.js`), al tocar cualquiera de los recuadros de firma (`box_tec` o `box_cli`), se abre `#padModal` ocupando toda la pantalla y bloqueando el scroll del fondo (`body.noscroll`) mediante `PointerEvents` y captura de alta frecuencia (`getCoalescedEvents`).
- Al guardar el trazo, `exportPng()` recorta el canvas al bounding box real del trazo y lo serializa como `data:image/png;base64,...` dentro de los inputs ocultos `#firma_tec_data` y `#firma_cli_data`.
- En el servidor (`parse_signature()` en `app.py`), al enviar como final (`accion="firmar"`):
  1. Valida formato PNG base64 y límite máximo (3 MB).
  2. Verifica con Pillow que el canal alfa no esté vacío ni sea un punto accidental (ancho + alto >= 30 px).
  3. Recorta al bounding box del trazo + 12 px de margen, aplana sobre fondo blanco y escala hasta un máximo de 900 px de ancho.

### 3.5. Guardado en Pendiente vs. Firma Final (`POST /ticket/<int:tid>/firmar`)
El formulario soporta dos flujos en el mismo endpoint:

1. **Guardar y poner en Pendiente (`accion="pendiente"`):**
   - No exige firmas ni completar la tarea final.
   - Cambia el estado del ticket en GLPI a `4` (Pendiente) vía `PUT Ticket/{tid}`.
   - Guarda/actualiza un único `ITILFollowup` con el resumen actual y el JSON serializado en `[PARTE_DATA:...:END_PARTE_DATA]` para que al reabrir el ticket continúen exactamente donde quedaron.
   - Si se cargaron tramos de horario válidos, crea o actualiza una única `TicketTask` con el tiempo trabajado hasta ese momento.

2. **Firmar y adjuntar al ticket (`accion="firmar"`):**
   - Valida tarea realizada, nombre del firmante del cliente y ambas firmas.
   - Calcula los minutos trabajados netos con `worked_minutes()` sumando los tramos `Comienzo -> Pendiente`, `Reinicio -> Pendiente` y `Reinicio -> Finalizado`.
   - **`build_pdf()` (ReportLab):** Dibuja una planilla A4 (`210 × 297 mm`) replicando fielmente el formulario impreso de Systems Corp: encabezado con `static/logo.png`, recuadro `X`, datos del pedido, bloque multi-equipo (soporta 1, 2 o más equipos con desborde automático), cajas en color dorado oficial (`#df962e`) para *NOTAS* y *Tarea realizada*, repuestos, tabla de 6 hitos horarios, grilla centrada `static/partners.png` (`30..180 mm`), firmas con aclaraciones y pie de página. Si algún texto largo o lista extensa de equipos supera la caja asignada, marca `"… (sigue en hoja 2)"` y anexa páginas de continuación automáticamente.
   - **Idempotencia sin duplicados en GLPI:** Antes o después de subir el nuevo PDF (`POST Document` + `POST Document_Item`), elimina documentos previos del parte técnico (`get_ticket_parte_documents`) y actualiza (en vez de duplicar) el `ITILFollowup` y la `TicketTask` asociados al parte.
   - Si el ticket estaba en estado `4` (Pendiente), lo pasa nuevamente a `2` (En curso).
   - Si se indicaron correos destinatarios y `SMTP_HOST` está configurado, `send_parte_email()` envía el PDF adjunto por correo electrónico (con soporte `STARTTLS` en puerto 587 o `SSL` en 465).

### 3.6. Monitoreo de Salud
- **`GET /healthz`:** Responde HTTP `200` con texto plano `"ok"`, utilizado tanto por el `HEALTHCHECK` de Docker como por `livenessProbe` y `readinessProbe` en Kubernetes.

---

## 4. Despliegue y Rol del `.dockerignore`

### 4.1. ¿Por qué existe `.dockerignore` y qué excluye?
Al ejecutar `docker build`, Docker envía todo el directorio como *build context* al daemon antes de ejecutar `Dockerfile`. Un `.dockerignore` estricto garantiza:
1. **Imágenes más pequeñas y rápidas:** No copia historiales de Git, suites de pruebas, documentación ni paquetes `.zip`.
2. **Cero filtración de credenciales:** Bloquea `.env`, `.env.*` y archivos de secretos para que jamás queden grabados dentro de una capa de la imagen.
3. **Separación entre código de ejecución y documentación/orquestación:** En producción el contenedor solo necesita `requirements.txt`, `app.py`, `templates/` y `static/`.

Archivos y carpetas excluidos explícitamente en `.dockerignore`:
- **Este documento y demás documentación:** `ARQUITECTURA.md`, `README.md`, `CHANGELOG.md`, `*.md`, `docs/`.
- **Control de versiones y CI/CD:** `.git/`, `.gitignore`, `.gitattributes`, `.github/`.
- **Configuración local y secretos:** `.env`, `.env.*`, `.env.example`.
- **Orquestación e infraestructura externa:** `k8s/`, `docker-compose.yml`, `docker-compose.*.yml`, `Dockerfile`, `.dockerignore`, `actualizar.sh`, `push-to-github.bat`.
- **Pruebas y artefactos temporales:** `tests/`, `pytest.ini`, `.pytest_cache/`, `mock_out/`, `shots/`, `.coverage`, `htmlcov/`.
- **Cachés Python, entornos y empaquetados:** `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `env/`, `*.zip`, `*.tar.gz`, `*.bak`, `.vscode/`, `.idea/`.

### 4.2. Opciones de ejecución
- **Docker Compose (servidor standalone):** Escucha en puerto `8090` del host hacia `8000` del contenedor, inyecta `.env` y monta `./app.py`, `./templates` y `./static` en modo solo lectura (`:ro`). Comando: `docker compose up -d --build --force-recreate`.
- **Kubernetes (`k8s/`):** Usa la imagen compilada a partir del mismo `Dockerfile` raíz con usuario no privilegiado UID `1000`, `ConfigMap` (`k8s/02-configmap.yaml`), `Secret` (`k8s/01-secret.yaml.example`), `Deployment` con 2 réplicas, `Service` (`ClusterIP`) e `Ingress`. Comando: `kubectl apply -k k8s/`.

---

## 5. Pruebas Automatizadas (`tests/` y `pytest.ini`)

El proyecto incluye una suite sin dependencia de un GLPI real usando `tests/mock_glpi.py`:
- **`tests/test_flujo.py`:** Valida redirección sin login, rechazo de claves erróneas, precarga del ticket, guardado de borrador en *Pendiente*, generación real de PDF A4, cálculo de minutos descontando pausas y salto automático a hoja 2.
- **`tests/test_movil.py`:** Valida con Playwright (viewport táctil `390×760`) la apertura del panel a pantalla completa, bloqueo de scroll, rotación horizontal y guardado sin errores de JavaScript.
