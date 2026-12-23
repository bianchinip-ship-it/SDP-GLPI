# Changelog — S.P.D (Sistema de Parte Digital)

## [1.4.0] - 2026-12-23
### Reestructuración y Documentación
- Eliminada la carpeta redundante `spd-k8s` y unificada la estructura del proyecto en la raíz (`app.py`, `Dockerfile`, `requirements.txt`, `static/`, `templates/`, `tests/`, `k8s/`).
- Añadido `ARQUITECTURA.md` con documentación técnica detallada de estructura, flujo interno y exclusiones de build.
- Ampliado `.dockerignore` para excluir explícitamente documentación (`ARQUITECTURA.md`, `README.md`, `CHANGELOG.md`), manifiestos `k8s/`, pruebas (`tests/`, `pytest.ini`), secretos (`.env*`) y artefactos temporales.
- Agregado `pytest.ini` y directorio `tests/` en la raíz del proyecto.
- Unificado `Dockerfile` en raíz con usuario no privilegiado (`UID 1000`) compatible tanto con Docker Compose como con Kubernetes.

## [1.3.0] - 2026-11-30
### Mejoras Visuales y Correcciones
- Reemplazado `static/partners.png` por nueva grilla `2×4` a color de alta resolución (2150×500 px) con los partners actuales (`IBM Gold Partner`, `HPE`, `HP Partner First`, `Huawei`, `Broadcom VMware`, `Red Hat Premier`, `f5`, `Fortinet Engage`).
- Ajustado el encuadre de partners en `build_pdf()` (`30..180 mm`, centro `105 mm`) manteniendo la distribución original del parte.
- Corregido bug visual en `static/app.css` por reglas `[hidden]` sobrescritas en `.sigimg` y `.sigactions`.
- Corregida sintaxis Jinja en `templates/ticket.html` (`window.PARTE.initialEquipos`) y manejo seguro de correos adicionales en `static/firma.js`.
- Agregados volúmenes de solo lectura en `docker-compose.yml` y script `actualizar.sh`.

## [1.2.0] - 2026-11-24
### Preparación Kubernetes y UX del Ticket
- Incorporados manifiestos de Kubernetes (`k8s/00-namespace.yaml` a `k8s/05-ingress.yaml` y `k8s/kustomization.yaml`).
- Añadido desplegable con resumen de contexto original del ticket y enlace directo *"Ver información completa del caso"* en `templates/ticket.html`.
- Añadido soporte de múltiples equipos en formulario y PDF, más guardado de avance en estado *Pendiente* sin duplicar documentos ni seguimientos en GLPI.

## [1.1.0] - 2026-11-04
### Identidad Visual S.P.D y Notificaciones SMTP
- Rediseño del frontend bajo la identidad **S.P.D (Sistema de Parte Digital)** con barra superior estilo GLPI y favicon propio.
- Envío automático del PDF firmado por correo electrónico mediante SMTP (`STARTTLS`/`SSL`) con detección automática de correos del cliente desde GLPI.

## [1.0.0] - 2026-10-30
### Versión Inicial
- Aplicación Flask conectada a la API REST de GLPI con firma manuscrita táctil en pantalla completa y generación de PDF A4 replicando la planilla física de Systems Corp.
