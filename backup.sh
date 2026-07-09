#!/bin/bash
# Backup harian VMS database (TAPAK)
# Simpan 7 hari terakhir

DB="/home/ubuntu/vms-kph/backend/vms.db"
BACKUP_DIR="/home/ubuntu/vms-kph/backups"
RETENTION=7

mkdir -p "$BACKUP_DIR"

TIMESTAMP=$(date +%Y%m%d)
cp "$DB" "$BACKUP_DIR/vms-${TIMESTAMP}.db"

# Hapus backup > 7 hari
find "$BACKUP_DIR" -name "vms-*.db" -mtime +$RETENTION -delete

echo "$(date '+%Y-%m-%d %H:%M:%S') Backup OK: vms-${TIMESTAMP}.db ($(wc -c < "$BACKUP_DIR/vms-${TIMESTAMP}.db") bytes)"
