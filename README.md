# S.P.D (Sistema de Parte Digital) - Kubernetes Edition

Versión reestructurada para despliegue en Kubernetes y compilación automática mediante GitHub Actions (`ghcr.io`).

## Estructura del Repositorio (`develop`)

- `src/`: Código fuente Flask, plantillas HTML y recursos estáticos (incluidos los nuevos logos de partners a color).
- `k8s/`: Manifiestos de Kubernetes (`Namespace`, `ConfigMap`, `Secret` de ejemplo, `Deployment`, `Service`, `Ingress`, `Kustomization`).
- `.github/workflows/docker-publish.yml`: Pipeline CI/CD que compila el contenedor y lo publica en `ghcr.io/bianchinip-ship-it/sdp-glpi` automáticamente al hacer push.
- `Dockerfile`: Imagen de producción Python 3.12 + Gunicorn con usuario no privilegiado (UID 1000).

## Despliegue en Kubernetes

### 1. Clonar la rama `develop`
```bash
git clone -b develop https://github.com/bianchinip-ship-it/SDP-GLPI.git
cd SDP-GLPI
```

### 2. Crear el Namespace y Secretos
```bash
kubectl create namespace spd

kubectl create secret generic spd-secrets \
  --namespace spd \
  --from-literal=SECRET_KEY="tu-clave-secreta-aleatoria" \
  --from-literal=GLPI_APP_TOKEN="tu-app-token-glpi" \
  --from-literal=SMTP_PASSWORD="tu-smtp-password"
```

*(Si el paquete `ghcr.io` es privado, crear además un `imagePullSecret` o hacerlo público en GitHub Packages).*

### 3. Aplicar los Manifiestos
```bash
kubectl apply -k k8s/
```

### 4. Verificar Estado y Probar en Local
```bash
kubectl get pods -n spd
kubectl port-forward svc/spd-service 8090:80 -n spd
```
Abrir `http://localhost:8090` (recordar poner `COOKIE_SECURE: "0"` en `k8s/02-configmap.yaml` si probás por HTTP sin Ingress HTTPS).
