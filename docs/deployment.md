# Deploying DocuQuery

This covers the Docker image, the Azure AKS setup, and the GitLab pipeline.

## Docker

Build and run the standalone platform image:

```bash
docker build -t docuquery:local ./app
docker run --rm -p 8000:8000 docuquery:local
curl http://localhost:8000/health
```

Expected health response:

```json
{"status":"ok","service":"docuquery","version":"1.0.0"}
```

The image runs as UID `10001` and defaults to mock/demo configuration. Override settings with
environment variables for other platform settings. Use the root Dockerfile and Docker Compose path
for the full PostgreSQL, Chroma, embeddings, and real-provider dependency set.

## Terraform AKS Provisioning

Basic formatting and validation do not require an Azure deployment:

```bash
cd infra
terraform init
terraform fmt -check
terraform validate
```

With Azure credentials available:

```bash
terraform plan -var-file="terraform.tfvars.example"
terraform apply -var-file="terraform.tfvars.example"
```

`terraform apply` creates billable Azure resources. The configuration intentionally omits a remote
state backend and automatic apply stage; configure remote state before using it beyond a demo.
Never commit local state, plan files, credentials, or kubeconfig files.

## Helm Deployment

Validate rendering without a cluster:

```bash
helm lint helm/docuquery
helm template docuquery helm/docuquery
```

Deploy after the image is available to the cluster:

```bash
helm upgrade --install docuquery helm/docuquery \
  --namespace docuquery \
  --create-namespace \
  --set image.repository="<registry>/docuquery" \
  --set image.tag="<tag>"
```

Ingress and HPA are present but disabled by default. The chart configures two replicas, readiness
and liveness probes on `/health`, resource requests and limits, a dedicated service account,
ConfigMap-based environment variables, and Prometheus annotations for `/metrics`.

## GitLab CI/CD

The pipeline uses these stages:

1. `lint`: Ruff checks the Python application and tests.
2. `test`: pytest runs the retained RAG suite and platform smoke tests.
3. `build`: Docker builds a commit-SHA-tagged image and pushes only when registry variables exist.
4. `terraform`: Terraform formatting, initialization, and static validation run without apply.
5. `helm`: Helm linting and template rendering validate the Kubernetes package.
6. `deploy`: A manual job on the default branch logs into Azure, obtains AKS credentials, and runs
   `helm upgrade --install`.

Configure protected, masked GitLab CI variables:

```text
AZURE_CLIENT_ID
AZURE_CLIENT_SECRET
AZURE_TENANT_ID
AZURE_RESOURCE_GROUP
AKS_CLUSTER_NAME
CI_REGISTRY_USER
CI_REGISTRY_PASSWORD
CI_REGISTRY
CI_REGISTRY_IMAGE
```

The pipeline does not run `terraform apply` and does not deploy automatically from feature branches.

## Observability

- JSON access logs include `service`, `endpoint`, `status`, request ID, status code, and latency.
- `/health` supports lightweight probe mode or optional PostgreSQL and Chroma dependency checks.
- `/metrics` exposes Prometheus counters and latency histograms.
- Helm pod annotations advertise the `/metrics` endpoint to annotation-based Prometheus discovery.
- Kubernetes readiness and liveness probes call `/health`.

## Security Notes

- No secrets, `.env` files, Azure credentials, Terraform state, plans, or kubeconfigs are committed.
- Application settings and deployment credentials are supplied through environment variables.
- The standalone container runs as a non-root user.
- Kubernetes disables service-account token mounting and drops Linux capabilities.
- CPU and memory requests and limits are set in Helm values.
- The AKS deployment remains manual and default-branch-only.

## Helper Scripts

```bash
./scripts/local_test.sh
./scripts/docker_build.sh
./scripts/terraform_validate.sh
./scripts/helm_lint.sh
```
