# Manifiestos de Despliegue en Kubernetes - S.P.D (Sistema de Parte Digital)

Repositorio oficial de despliegue para la infraestructura de producción en Kubernetes del **Sistema de Parte Digital (S.P.D)** para GLPI.

## Contenido

| Archivo | Descripción |
|---|---|
| `00-namespace.yaml` | Define el namespace aislado `spd`. |
| `01-secret.yaml.example` | Plantilla para credenciales sensibles (`SECRET_KEY`, `GLPI_APP_TOKEN`, `SMTP_PASSWORD`). |
| `02-configmap.yaml` | Parámetros del entorno (URL de GLPI, encabezados de empresa, SMTP host/puerto, zona horaria). |
| `03-deployment.yaml` | Despliegue de alta disponibilidad (2 réplicas, liveness/readiness probes en `/healthz`, límites de CPU/RAM). |
| `04-service.yaml` | Servicio interno `ClusterIP` que expone el puerto 80 hacia el puerto 8000 del pod. |
| `05-ingress.yaml` | Enrutamiento HTTP/HTTPS para el dominio corporativo (`spd.local` o FQDN empresarial). |
| `kustomization.yaml` | Archivo de orquestación para aplicar todos los recursos en orden con un solo comando. |

---

## Guía de Despliegue en Producción

### 1. Clonar el repositorio en el servidor o nodo maestro
```bash
git clone https://github.com/bianchinip-ship-it/SDP-GLPI.git
cd SDP-GLPI
```

### 2. Crear los Secretos de Producción
Copia la plantilla y configura tus credenciales reales:
```bash
cp 01-secret.yaml.example 01-secret.yaml
nano 01-secret.yaml
```
Aplica el secreto:
```bash
kubectl apply -f 01-secret.yaml
```

*Alternativa directa por CLI:*
```bash
kubectl create namespace spd
kubectl create secret generic spd-secrets \
  --namespace spd \
  --from-literal=SECRET_KEY="tu_secret_key_32_bytes" \
  --from-literal=GLPI_APP_TOKEN="tu_app_token_glpi" \
  --from-literal=SMTP_PASSWORD="tu_smtp_app_password"
```

### 3. Ajustar Configuración en `02-configmap.yaml`
Verifica que la IP y puerto de tu GLPI (`GLPI_URL`), la URL pública y los datos de tu empresa sean correctos.

### 4. Desplegar todo con Kustomize
```bash
kubectl apply -k .
```

### 5. Verificar el estado del despliegue
```bash
kubectl get pods -n spd
kubectl get svc -n spd
kubectl get ingress -n spd
```
