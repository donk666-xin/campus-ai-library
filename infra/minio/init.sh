#!/bin/sh
set -eu
tries=0
until mc alias set internal http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null 2>&1; do
  tries=$((tries + 1))
  [ "$tries" -lt 60 ] || exit 1
  sleep 2
done
mc mb --ignore-existing "internal/$S3_BUCKET"
mc anonymous set none "internal/$S3_BUCKET"
mc admin user add internal "$S3_ACCESS_KEY" "$S3_SECRET_KEY" >/dev/null
cat > /tmp/campus-policy.json <<EOF
{"Version":"2012-10-17","Statement":[
{"Effect":"Allow","Action":["s3:ListBucket"],"Resource":["arn:aws:s3:::$S3_BUCKET"]},
{"Effect":"Allow","Action":["s3:GetObject","s3:PutObject","s3:DeleteObject"],"Resource":["arn:aws:s3:::$S3_BUCKET/*"]}
]}
EOF
mc admin policy create internal campus-storage /tmp/campus-policy.json >/dev/null
mc admin policy attach internal campus-storage --user "$S3_ACCESS_KEY" >/dev/null
# Uploaded originals may be needed for failed-task retries. Do not expire them by prefix.
