#!/usr/bin/env bash
# Creates the Harbor VTS topics. Idempotent: safe to run on every `make up`.
# Source of truth: docs/EVENTOS.md (topic table).
set -euo pipefail

BOOTSTRAP="${KAFKA_BOOTSTRAP:-kafka:9092}"
KT=/opt/kafka/bin/kafka-topics.sh

HOUR_24=86400000
DAYS_7=604800000

create() {
  local name="$1" partitions="$2"
  shift 2
  "$KT" --bootstrap-server "$BOOTSTRAP" --create --if-not-exists \
    --topic "$name" --partitions "$partitions" --replication-factor 1 "$@"
}

create ais.raw.v1          6 --config "retention.ms=${HOUR_24}"
create ais.raw.v1.dlq      1 --config "retention.ms=${DAYS_7}"
create vessel.position.v1  6 --config "retention.ms=${HOUR_24}"
create vessel.static.v1    6 --config "cleanup.policy=compact"
create alert.v1            3 --config "retention.ms=${DAYS_7}"

echo "Topics ready:"
"$KT" --bootstrap-server "$BOOTSTRAP" --list
