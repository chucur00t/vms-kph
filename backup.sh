#!/bin/bash
# Backup harian VMS database — MySQL (1Panel)
# Simpan 7 hari terakhir

BACKUP_DIR="/home/ubuntu/vms-kph/backups"
RETENTION=7
TIMESTAMP=$(date +%Y%m%d)
BACKUP_FILE="${BACKUP_DIR}/vms-${TIMESTAMP}.sql.gz"

mkdir -p "$BACKUP_DIR"

# Dump MySQL → gzip
docker exec mysql-1panel mysqldump -u root -pkph_2026_mysql \
  --single-transaction --quick vms_kph 2>/dev/null \
  | gzip -9 > "$BACKUP_FILE"

# Hapus backup > 7 hari
find "$BACKUP_DIR" -name "vms-*.sql.gz" -mtime +$RETENTION -delete

echo "$(date '+%Y-%m-%d %H:%M:%S') Backup OK: vms-${TIMESTAMP}.sql.gz ($(du -sh "$BACKUP_FILE" | cut -f1))"
