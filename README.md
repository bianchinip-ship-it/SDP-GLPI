# S.P.D — Sistema de Parte Digital con firma para GLPI

App web responsive (Python/Flask, Docker) para que el técnico complete el parte desde el celular o la computadora, firmen el técnico y el cliente en pantalla, y el PDF quede adjunto al ticket. **El PDF replica la planilla en papel de Systems Corp** (encabezado, Nº de talonario, equipos, fallas, tareas, repuestos, tabla Comienzo→Finalizado, logos oficiales y doble firma).

```
Celular del técnico ──HTTPS──► parte-glpi (esta app) ──API REST──► GLPI 11
                                  │  1. login con el usuario de GLPI del técnico
                                  │  2. genera el PDF con la planilla y las dos firmas
                                  └─ 3. lo sube como Documento y lo vincula al ticket
                                     4. agrega seguimiento (+ tarea con el tiempo trabajado)
```

No guarda nada en disco ni tiene base de datos: todo queda en GLPI. Cada acción se hace con el usuario del técnico, así que GLPI respeta sus permisos y el seguimiento figura a su nombre.

> **Documentación técnica y arquitectura:** Consultá [ARQUITECTURA.md](ARQUITECTURA.md) para ver en detalle la estructura de carpetas, el flujo interno y las exclusiones de `.dockerignore`. Para ver el historial de cambios, consultá [CHANGELOG.md](CHANGELOG.md).

---

## Paso 1 — Preparar GLPI

1. **Habilitar la API**: `Configuración > General > API`
   - *Habilitar API REST*: **Sí**
   - *Habilitar inicio de sesión con credenciales*: **Sí** (la app usa usuario y contraseña del técnico)
2. **Crear un cliente de API** (misma pantalla, "Clientes de la API" > Agregar):
   - Nombre: `parte-glpi`, Activo: Sí.
   - Rango de IP: para la primera prueba podés dejarlo abierto; en producción limitalo a la IP desde la que GLPI ve a la app (la del servidor Docker o de la red de Docker).
   - Generá/copiá el **App-Token**: lo vas a pegar en el `.env`.
3. **Permisos de los técnicos** (`Administración > Perfiles > [perfil del técnico]`): tienen que poder ver y actualizar sus tickets, agregar seguimientos y tareas, y **crear documentos y asociarlos a tickets**. Si algo de esto falta, GLPI responde error al subir el parte (ver "Problemas comunes").
4. *(Opcional)* Creá una categoría de documento "Parte técnico" (`Configuración > Desplegables > Gestión > Categorías de documentos`) y anotá su ID para el `.env`.

## Paso 2 — Configurar la app

```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_hex(32))"   # pegá el resultado en SECRET_KEY
nano .env
```

Lo mínimo a completar: `GLPI_URL`, `GLPI_APP_TOKEN`, `SECRET_KEY`. Revisá también `COMPANY_ADDRESS` y `COMPANY_EMAIL` (los datos del encabezado del PDF, que transcribí de la foto de la planilla: confirmá especialmente el teléfono).

**`GLPI_URL`** debe terminar en `/apirest.php` y tiene que ser alcanzable *desde el contenedor*:
- Más simple: la URL pública, `https://glpi.tuempresa.com/apirest.php`.
- Si GLPI está en otro contenedor de la misma red de Docker: `http://nombre-del-contenedor/apirest.php`. Para eso hay que unir `parte-glpi` a esa red (hay un bloque comentado en `docker-compose.yml`; la red se ve con `docker network ls`).

## Paso 3 — Levantar el contenedor

```bash
docker compose up -d --build
docker compose logs -f parte-glpi      # Ctrl+C para salir
curl http://localhost:8090/healthz      # debe responder: ok
```

Probá desde el celular con `http://IP-DEL-SERVIDOR:8090` (misma red WiFi) antes de publicarla.

### Despliegue en Kubernetes (`k8s/`)
```bash
kubectl create namespace spd
kubectl create secret generic spd-secrets \
  --namespace spd \
  --from-literal=SECRET_KEY="tu-clave-secreta" \
  --from-literal=GLPI_APP_TOKEN="tu-app-token" \
  --from-literal=SMTP_PASSWORD="tu-smtp-password"
kubectl apply -k k8s/
```

## Paso 4 — Publicarla con HTTPS

El técnico va a entrar con su contraseña desde afuera, así que **tiene que ir por HTTPS**. Publicá la app igual que publicaste GLPI (tu proxy inverso: Nginx, Nginx Proxy Manager, Traefik, Caddy…), por ejemplo en `https://parte.tuempresa.com`, apuntando a `parte-glpi:8000`.

Cuando funcione por HTTPS:
- Poné `COOKIE_SECURE=1` en el `.env` y reiniciá: `docker compose up -d`.
- Quitá el bloque `ports:` del compose si el proxy está en la misma red de Docker.

## Paso 5 — Probar el flujo completo

1. Creá un ticket de prueba y asignátelo.
2. Desde el celular abrí `https://parte.tuempresa.com`, entrá con tu usuario de GLPI.
3. Abrí el ticket (aparece en "Mis tickets" o por número), completá el parte, firmá como técnico, hacé firmar al cliente y tocá **Firmar y adjuntar al ticket**.
4. En GLPI, en el ticket, verificá: pestaña **Documentos** (el PDF), un **Seguimiento** nuevo y, si cargaste minutos, una **Tarea** con el tiempo.
5. Mesa de ayuda cierra el ticket como siempre.

## Cómo se completa cada parte de la planilla

| En la planilla | En la app |
|---|---|
| Nº (5926) | Número del ticket de GLPI |
| Fecha / Hora | Precargadas con el momento actual (editables) |
| Cliente / Dirección | Precargadas con la entidad y la ubicación del ticket (editables) |
| Nº pedido/presupuesto, Equipos, Tipo de falla | Campos libres. El apartado de equipos permite sumar múltiples dispositivos (Equipo, Modelo, Nº de serie) con «+ AGREGAR EQUIPO» y visualizarlos en una tabla dinámica inferior |
| Notificación por correo | Opcional: detecta automáticamente el correo del cliente desde el usuario o la descripción del ticket en GLPI, y permite sumar destinatarios adicionales para enviarles una copia en PDF del parte firmado |
| Notas / Tarea realizada / Repuestos | Texto libre. Si no entra en los renglones, el PDF dice «sigue en hoja 2» y agrega una hoja de continuación |
| Comienzo, Pendiente, Reinicio, Finalizado (Fecha, Hora, T.V.) | Fecha y hora con botón «Ahora»; T.V. es texto libre. Con Comienzo y Finalizado cargados, el tiempo trabajado (descontando las pausas) se registra solo como Tarea del ticket |
| Guardar y poner en Pendiente | Permite guardar el avance sin firmas: preserva todos los datos en GLPI, cambia el ticket a estado "Pendiente" y computa el tiempo trabajado hasta ese momento |
| Firma del técnico / Aclaración | Firma en pantalla completa + nombre del técnico (de su sesión). Se firma de forma manual en cada parte (no se recuerda firma previa) |
| Firma del cliente / Aclaración | Firma en pantalla completa + nombre |
| Un parte por ticket | Al actualizar o volver a firmar un parte, el sistema reemplaza el PDF anterior y actualiza el seguimiento y la tarea en GLPI para evitar duplicados |

No se incluyó la marca «Triplicado» del margen, que corresponde al talonario en papel.

## Logos del encabezado y de partners

`static/logo.png` corresponde al encabezado de la planilla y `static/partners.png` contiene la grilla actual 2×4 a color en alta resolución (2150×500 px). Si necesitás actualizar alguno, reemplazá el archivo manteniendo el nombre y reconstruí: `docker compose up -d --build`.

## Paso 6 — Que el técnico llegue al parte con un toque

Para no buscar el ticket a mano, agregá el link en la notificación de asignación de GLPI
(`Configuración > Notificaciones > Plantillas de notificación > Tickets > Nueva asignación / Ticket asignado`):

```
Parte técnico: https://parte.tuempresa.com/ticket/##ticket.id##
```

(`##ticket.id##` es una etiqueta de plantilla de GLPI; confirmá en tu versión que la lista de etiquetas disponibles la incluye.) El técnico también puede guardar la app en la pantalla de inicio del celular.

---

## Problemas comunes

| Síntoma | Causa probable |
|---|---|
| "GLPI devolvió una respuesta que no es JSON" | `GLPI_URL` no termina en `/apirest.php` o apunta a otra cosa. |
| `ERROR_WRONG_APP_TOKEN_PARAMETER` / `ERROR_APP_TOKEN_PARAMETERS_MISSING` | App-Token mal pegado, cliente API inactivo o IP no permitida en el cliente de API. |
| 400 al entrar, mensaje sobre credenciales | Falta habilitar "inicio de sesión con credenciales" en `Configuración > General > API`. |
| "Usuario o contraseña incorrectos" | Usuario de GLPI inexistente/inactivo (usar el login, no el email). |
| `ERROR_GLPI_ADD` o 403 al subir el PDF | El perfil del técnico no puede crear documentos o asociarlos al ticket. |
| El PDF sube pero no hay seguimiento/tarea | Falta permiso de seguimientos/tareas; la app avisa y el parte queda adjunto igual. |
| El seguimiento muestra `<p>` literales | Poné `FOLLOWUP_HTML=0` en el `.env`. |
| Error de certificado al llamar a GLPI | Certificado propio sin CA válida. Lo correcto es instalar la CA; `GLPI_VERIFY_TLS=0` solo para pruebas. |
| "Mis tickets" aparece vacío | No hay tickets asignados abiertos, o la búsqueda no está permitida; igual podés abrir por número. |
| Después de loguear vuelve al login (en http) | `COOKIE_SECURE=1` sin HTTPS. Usá `0` en pruebas por http. |

## Cómo se firma en el celular

En el formulario, cada firma es un recuadro «Tocar para firmar». Al tocarlo se abre un panel **a pantalla completa** (la página de atrás queda quieta, así no se mueve al firmar). Se firma con el dedo, y se puede girar el celular en horizontal para tener más lugar. Botones: **Borrar** (limpia el trazo), **Cancelar** (cierra sin guardar) y **Guardar firma** (la deja en el parte). Después se puede **Volver a firmar** o **Borrar** desde el formulario.

## Probar sin GLPI (opcional)

```bash
pip install flask requests reportlab pillow
MOCK_OUT=./mock_out python tests/mock_glpi.py &     # GLPI simulado en :9001
MOCK_OUT=./mock_out python tests/test_flujo.py       # recorre el flujo y genera un PDF de ejemplo
```

`tests/test_movil.py` prueba la firma en un celular emulado (requiere `pip install playwright` y un Chromium); el docstring del archivo explica cómo correrlo.

Esto valida la lógica de la app, **no** reemplaza la prueba contra tu GLPI real (Paso 5).

## Notas de seguridad y alcance

- La firma es una imagen manuscrita en pantalla incrustada en el PDF, junto con técnico, fecha y hora. Es una firma electrónica simple: sirve como constancia de conformidad. Si necesitan validez legal reforzada, consultalo con quien corresponda en tu empresa.
- La app no guarda contraseñas: las usa solo para abrir sesión en GLPI. La sesión de GLPI vive en una cookie firmada.
- Si querés limitar quién puede abrir la app, restringila a nivel proxy (VPN, IPs, etc.), además del login de GLPI.

## Para personalizar

- **Campos del parte**: `templates/ticket.html` (formulario) y `build_pdf()` en `app.py` (PDF; las posiciones están en mm desde el borde superior, comentadas por sección).
- **Fotos del trabajo**: se puede sumar un campo de archivos y subirlas con el mismo mecanismo de `Document`/`Document_Item`.
- Tras cambiar código: `docker compose up -d --build`.
