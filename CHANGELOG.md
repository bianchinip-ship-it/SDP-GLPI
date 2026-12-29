# Changelog — S.P.D (Sistema de Parte Digital)

## [1.5.0] - 2026-12-28
### Permisos Técnico, Plugin Fields, Modo Oscuro y Sanitización
- Corregida la subida de partes con perfil **Técnico** (`ERROR_GLPI_ADD`): alinea entidad activa, vincula `Ticket` en el manifiesto, implementa adjunto nativo vía `ITILFollowup` y soporte opcional para `GLPI_UPLOAD_USER_TOKEN`.
- Agregada sincronización automática de los hitos **Comienzo**, **Reinicio** y **Finalizacion** contra el plugin **Fields (`Campos adicionales`)** de GLPI (`listSearchOptions/Ticket` + `PluginFieldsTicket*`).
- Incorporado **Modo Oscuro** completo inspirado en GLPI Auror con botón selector en la barra superior y persistencia en `localStorage`.
- Eliminada la carpeta `k8s` del repositorio y removidos datos sensibles de organización de archivos de configuración, código por defecto y documentación.

## [1.4.0] - 2026-12-23
### Reestructuración y Documentación
- Eliminada la carpeta redundante `spd-k8s` y unificada la estructura del proyecto en la raíz (`app.py`, `Dockerfile`, `requirements.txt`, `static/`, `templates/`, `tests/`).
- Añadido `ARQUITECTURA.md` con documentación técnica detallada de estructura, flujo interno y exclusiones de build.
- Ampliado `.dockerignore` para excluir explícitamente documentación (`ARQUITECTURA.md`, `README.md`, `CHANGELOG.md`), pruebas (`tests/`, `pytest.ini`), secretos (`.env*`) y artefactos temporales.
- Agregado `pytest.ini` y directorio `tests/` en la raíz del proyecto.

## [1.3.0] - 2026-11-30
### Mejoras Visuales y Correcciones
- Reemplazado `static/partners.png` por nueva grilla `2×4` a color de alta resolución (2150×500 px).
- Ajustado el encuadre de partners en `build_pdf()` (`30..180 mm`, centro `105 mm`) manteniendo la distribución original del parte.
- Corregido bug visual en `static/app.css` por reglas `[hidden]` sobrescritas en `.sigimg` y `.sigactions`.
- Corregida sintaxis Jinja en `templates/ticket.html` (`window.PARTE.initialEquipos`) y manejo seguro de correos adicionales en `static/firma.js`.

## [1.2.0] - 2026-11-24
### UX del Ticket
- Añadido desplegable con resumen de contexto original del ticket y enlace directo *"Ver información completa del caso"* en `templates/ticket.html`.
- Añadido soporte de múltiples equipos en formulario y PDF, más guardado de avance en estado *Pendiente* sin duplicar documentos ni seguimientos en GLPI.

## [1.1.0] - 2026-11-04
### Identidad Visual S.P.D y Notificaciones SMTP
- Rediseño del frontend bajo la identidad **S.P.D (Sistema de Parte Digital)** con barra superior estilo GLPI y favicon propio.
- Envío automático del PDF firmado por correo electrónico mediante SMTP (`STARTTLS`/`SSL`) con detección automática de correos del cliente desde GLPI.

## [1.0.0] - 2026-10-30
### Versión Inicial
- Aplicación Flask conectada a la API REST de GLPI con firma manuscrita táctil en pantalla completa y generación de PDF A4 replicando la planilla física.
