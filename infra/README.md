# Infraestructura de despliegue (AWS)

Artefactos de la [spec 010](../docs/specs/010-despliegue-aws-s3-lambda.md). Esta carpeta concentra todo lo que no es código de aplicación, para que el despliegue no dependa de pasos manuales dispersos.

```
infra/
├── cloudformation/
│   └── frontend.yaml          # bucket S3 privado + CloudFront + OAC + funcion de reescritura
├── cloudfront/
│   └── rewrite-index.js       # copia legible de la funcion viewer-request
└── scripts/
    ├── deploy-frontend.sh     # build + s3 sync + invalidacion
    └── package-lambda.sh      # zip del backend para AWS Lambda
```

## 1. Crear la infraestructura (una sola vez por ambiente)

```bash
aws cloudformation deploy \
  --template-file infra/cloudformation/frontend.yaml \
  --stack-name tonal-tech-landing-staging \
  --parameter-overrides Environment=staging \
  --capabilities CAPABILITY_IAM
```

Con dominio propio:

```bash
aws cloudformation deploy \
  --template-file infra/cloudformation/frontend.yaml \
  --stack-name tonal-tech-landing-prod \
  --parameter-overrides \
    Environment=prod \
    DomainName=www.example.com \
    CertificateArn=arn:aws:acm:us-east-1:123456789012:certificate/xxxx \
  --capabilities CAPABILITY_IAM
```

El certificado ACM debe estar en `us-east-1` (requisito de CloudFront).

## 2. Leer las salidas

```bash
aws cloudformation describe-stacks \
  --stack-name tonal-tech-landing-staging \
  --query 'Stacks[0].Outputs' \
  --output table
```

Salidas: `BucketName`, `DistributionId`, `DistributionDomainName`, `SiteUrl`.

## 3. Desplegar el sitio

```bash
BUCKET=tonal-tech-landing-staging \
DISTRIBUTION_ID=EXXXXXXXXXXXXX \
NEXT_PUBLIC_API_BASE_URL=https://api.example.com \
./infra/scripts/deploy-frontend.sh
```

El script construye `out/`, sincroniza `_next/static/` con caché inmutable, sincroniza el resto con `--delete` y caché corta, e invalida `/*`.

## 4. Verificar

```bash
curl -sI https://<DistributionDomainName>/ | head -1        # 200
curl -sI https://<DistributionDomainName>/academy/ | head -1 # 200
curl -sI https://<DistributionDomainName>/no-existe/ | head -1 # 404
```

## 5. Empaquetar el backend para Lambda

```bash
PYTHON_BIN=.venv/bin/python ./infra/scripts/package-lambda.sh
```

Genera `build/lambda.zip` (arm64, Python 3.12) con `backend/` y las dependencias de `backend/requirements-lambda.txt`. Excluye `backend/tests`, `.env*`, `__pycache__`, `*.pyc` y el `Dockerfile`. Falla si el zip supera 50 MB.

Variables opcionales: `LAMBDA_PLATFORM` (por defecto `manylinux2014_aarch64`), `LAMBDA_PY_VERSION` (por defecto `3.12`) y `PYTHON_BIN`.

Verificación local del artefacto (plataforma x86_64):

```bash
LAMBDA_PLATFORM=manylinux2014_x86_64 LAMBDA_PY_VERSION=3.14 \
  PYTHON_BIN=.venv/bin/python ./infra/scripts/package-lambda.sh /tmp/lambda-local.zip
```

## 6. Notas

- El bucket es privado: el acceso directo por URL de S3 devuelve 403. Solo CloudFront lee mediante OAC.
- `NEXT_PUBLIC_BASE_PATH` vacío sirve el sitio en la raíz. Para GitHub Pages se sigue usando `/tonal-tech-landing` (ver `.github/workflows/deploy.yml`).
- La invalidación `/*` se cuenta como una sola ruta, pero tiene costo: agrupar despliegues.
- El rollback del frontend se apoya en el versionado del bucket: restaurar la versión anterior de los objetos o re-sincronizar el artefacto del commit previo.
