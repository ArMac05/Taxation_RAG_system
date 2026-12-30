#!/bin/bash
# Builds the website and puts it on AWS. Sign in first with: aws login
#
#   infra/deploy-website.sh https://<the backend's address>
#
# The first run also creates the bucket and CloudFront, which takes a few minutes.
set -euo pipefail

STACK=tax-rag-website
export AWS_REGION=us-east-1
export AWS_PAGER=""

API_URL=${1:-}
if [[ ! $API_URL =~ ^https:// ]]; then
    echo "Usage: $0 https://<the backend's address>" >&2
    exit 1
fi
cd "$(dirname "$0")/.."

echo "Building the website"
# Set here, it wins over the address in frontend/.env.local
VITE_API_URL=$API_URL npm run build --prefix frontend

echo "Creating or updating the bucket and CloudFront"
aws cloudformation deploy --stack-name "$STACK" --template-file infra/website.yaml \
    --no-fail-on-empty-changeset

output() {
    aws cloudformation describe-stacks --stack-name "$STACK" \
        --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
BUCKET=$(output Bucket)

echo "Uploading"
# Files in assets/ get a new name whenever they change, so browsers can keep them. They go
# first: the new index.html must not point to files that aren't there yet.
aws s3 sync frontend/dist/assets "s3://$BUCKET/assets" \
    --cache-control "public, max-age=31536000, immutable"
aws s3 sync frontend/dist "s3://$BUCKET" --exclude "assets/*" --cache-control "no-cache"
aws cloudfront create-invalidation --distribution-id "$(output DistributionId)" \
    --paths "/*" --query Invalidation.Status --output text

echo "Done: $(output Address)"
