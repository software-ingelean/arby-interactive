#!/bin/sh
# Run with sudo from the checkout after stopping Arby (including manual runs).
set -eu

if [ "$(id -u)" -ne 0 ]; then
    echo 'Ejecuta este script con sudo.' >&2
    exit 1
fi

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
getent group arby-support >/dev/null
for service in arby.service arby-portal.service; do
    if systemctl is-active --quiet "$service"; then
        echo "Detén $service antes de reparar los permisos." >&2
        exit 1
    fi
done

config_dir="$project_dir/config"
if [ -L "$config_dir" ]; then
    echo 'config debe ser un directorio del proyecto, no un enlace simbólico.' >&2
    exit 1
fi
mkdir -p "$config_dir"
chgrp arby-support "$config_dir"
chmod 2770 "$config_dir"

# SQLite may need to recover a journal even when opening a read-only connection.
# Preserve these files: deleting them can lose committed data or prevent recovery.
for suffix in '' -journal -wal -shm; do
    file="$config_dir/arby_settings.sqlite3$suffix"
    if [ -L "$file" ]; then
        echo "No se modificará el enlace simbólico: $file" >&2
        exit 1
    fi
    if [ -f "$file" ]; then
        chgrp arby-support "$file"
        chmod 0660 "$file"
    fi
done
echo 'Permisos reparados. Inicia los servicios después de revisar Group y UMask.'
