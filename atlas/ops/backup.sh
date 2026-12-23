#!/bin/sh
set -eu
umask 077
export LC_ALL=C

BACKUP_DIR="${BACKUP_DIR:-/backups}"
KEEP="${ATLAS_BACKUP_KEEP:-14}"
SCRATCH_DB="atlas_restore_check"
DAY_SECONDS=86400
RETRY_SECONDS=900
DUMP_GLOB='atlas-[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z.dump'

PGHOST="${PGHOST:-db}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-atlas}"
PGDATABASE="${PGDATABASE:-atlas}"
export PGHOST PGPORT PGUSER PGDATABASE

case "$KEEP" in
	''|*[!0-9]*|0*)
		printf '%s backup error: ATLAS_BACKUP_KEEP must be a positive integer\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >&2
		exit 1
		;;
esac

stop=0
sleep_pid=""
tmp_file=""

log() {
	printf '%s backup: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1"
}

log_err() {
	printf '%s backup error: %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$1" >&2
}

on_stop() {
	stop=1
	if [ -n "$sleep_pid" ]; then
		kill "$sleep_pid" 2>/dev/null || true
	fi
}

trap on_stop TERM INT

pause() {
	[ "$stop" -eq 0 ] || return 0
	sleep "$1" &
	sleep_pid=$!
	if [ "$stop" -ne 0 ]; then
		kill "$sleep_pid" 2>/dev/null || true
	fi
	wait "$sleep_pid" 2>/dev/null || true
	sleep_pid=""
}

cleanup() {
	if [ -n "$tmp_file" ] && [ -e "$tmp_file" ]; then
		rm -f "$tmp_file"
	fi
	tmp_file=""
	dropdb --if-exists "$SCRATCH_DB" >/dev/null 2>&1 || true
}

table_count() {
	psql -v ON_ERROR_STOP=1 -At -d "$1" -c "SELECT count(*) FROM public.\"$2\""
}

check_count() {
	tbl="$1"
	live="$2"
	restored="$3"
	case "$live" in
		''|*[!0-9]*)
			log_err "invalid live row count for $tbl"
			return 1
			;;
	esac
	case "$restored" in
		''|*[!0-9]*)
			log_err "invalid restored row count for $tbl"
			return 1
			;;
	esac
	if [ "$restored" -lt "$live" ]; then
		log_err "row count mismatch for $tbl: live=$live restored=$restored"
		return 1
	fi
}

prune_old() {
	# ISO UTC timestamps sort oldest-first under LC_ALL=C; only our dump pattern is touched.
	set -- "$BACKUP_DIR"/$DUMP_GLOB
	if [ "$1" = "$BACKUP_DIR/$DUMP_GLOB" ]; then
		return 0
	fi
	excess=$(( $# - KEEP ))
	while [ "$excess" -gt 0 ]; do
		if [ -f "$1" ]; then
			rm -f "$1" || log_err "could not remove old dump $1"
		fi
		shift
		excess=$(( excess - 1 ))
	done
}

run_backup() {
	stamp="$(date -u +%Y%m%dT%H%M%SZ)"
	tmp_file="$BACKUP_DIR/.atlas-${stamp}.dump.tmp"
	final_file="$BACKUP_DIR/atlas-${stamp}.dump"

	rm -f "$BACKUP_DIR"/.atlas-*.dump.tmp  # left by a container that was killed
	if ! mkdir -p "$BACKUP_DIR"; then
		log_err "could not create backup directory"
		return 1
	fi

	live_demand="$(table_count "$PGDATABASE" demand_observation)" || {
		log_err "could not count demand_observation in $PGDATABASE"
		cleanup
		return 1
	}
	live_audit="$(table_count "$PGDATABASE" audit_event)" || {
		log_err "could not count audit_event in $PGDATABASE"
		cleanup
		return 1
	}
	live_user="$(table_count "$PGDATABASE" app_user)" || {
		log_err "could not count app_user in $PGDATABASE"
		cleanup
		return 1
	}

	if ! pg_dump -Fc -f "$tmp_file" "$PGDATABASE"; then
		log_err "pg_dump failed"
		cleanup
		return 1
	fi

	if ! dropdb --if-exists "$SCRATCH_DB"; then
		log_err "could not drop existing scratch database $SCRATCH_DB"
		cleanup
		return 1
	fi
	if ! createdb "$SCRATCH_DB"; then
		log_err "could not create scratch database $SCRATCH_DB"
		cleanup
		return 1
	fi
	if ! pg_restore -d "$SCRATCH_DB" --exit-on-error "$tmp_file"; then
		log_err "pg_restore into $SCRATCH_DB failed"
		cleanup
		return 1
	fi

	restored_demand="$(table_count "$SCRATCH_DB" demand_observation)" || {
		log_err "could not count demand_observation in $SCRATCH_DB"
		cleanup
		return 1
	}
	restored_audit="$(table_count "$SCRATCH_DB" audit_event)" || {
		log_err "could not count audit_event in $SCRATCH_DB"
		cleanup
		return 1
	}
	restored_user="$(table_count "$SCRATCH_DB" app_user)" || {
		log_err "could not count app_user in $SCRATCH_DB"
		cleanup
		return 1
	}

	check_count demand_observation "$live_demand" "$restored_demand" || { cleanup; return 1; }
	check_count audit_event "$live_audit" "$restored_audit" || { cleanup; return 1; }
	check_count app_user "$live_user" "$restored_user" || { cleanup; return 1; }

	if ! dropdb "$SCRATCH_DB"; then
		log_err "could not drop scratch database $SCRATCH_DB"
		cleanup
		return 1
	fi

	if ! mv "$tmp_file" "$final_file"; then
		log_err "could not rename temporary dump to $final_file"
		cleanup
		return 1
	fi
	tmp_file=""

	if ! touch "$BACKUP_DIR/last_ok"; then
		log_err "could not update $BACKUP_DIR/last_ok"
		return 1
	fi

	prune_old
	log "ok: atlas-${stamp}.dump"
}

while [ "$stop" -eq 0 ]; do
	if run_backup; then
		pause "$DAY_SECONDS"
	else
		pause "$RETRY_SECONDS"
	fi
done
