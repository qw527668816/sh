#!/usr/bin/env bash
# Hardlink/symlink/copy/move sync engine
# See ticket: Implement sync.sh execution engine with cross-filesystem policies, tagging cleanup, and dry-run logging

set -Eeuo pipefail

# Global defaults
METHOD="hardlink"                   # hardlink|symlink|copy_preserve|copy_reflink_auto|move
CROSS_POLICY="skip"                 # skip|fallback_copy|fallback_reflink_auto|move
DELAY_MIN=0                          # minutes
SAME_FS=0                            # 1 => add -xdev to find
CLEANUP_ENABLED=0                    # 1 => run cleanup after processing
LOG_DIR="${LOG_DIR:-/data/logs}"    # can be overridden via env
RETENTION_ENABLED=${LOG_RETENTION_ENABLED:-1}
RETENTION_DAYS=${LOG_RETENTION_DAYS:-7}
DRY_RUN=0
VERBOSE=${VERBOSE:-1}

# for tests: allow forcing cross-device detection
FORCE_CROSS_DEVICE=${FORCE_CROSS_DEVICE:-0}

# runtime state
DEST=""
declare -a SOURCES
declare -a EXCLUDES

RUN_ID="$(date +%Y%m%d-%H%M%S)"
LOG_FILE=""
LOCK_FD=0
LOCK_FILE=""
XATTR_AVAILABLE=0
MANIFEST_FILE=""

# -------------- Logging --------------
ts() { date +"%Y-%m-%dT%H:%M:%S%z"; }
log() {
  local level=$1; shift
  local msg="$*"
  local line="[$(ts)] [$level] $msg"
  echo "$line"
  if [[ -n "${LOG_FILE:-}" ]]; then
    echo "$line" >>"$LOG_FILE"
  fi
}

# -------------- Error handling --------------
cleanup_on_exit() {
  local ec=$?
  if [[ $ec -ne 0 ]]; then
    log ERROR "Exiting with status $ec"
  else
    log INFO "Completed successfully"
  fi
  # release lock
  if [[ $LOCK_FD -ne 0 ]]; then
    flock -u "$LOCK_FD" || true
  fi
}
trap cleanup_on_exit EXIT
trap 'log ERROR "Interrupted"; exit 2' INT TERM

# -------------- Utils --------------
trim() { sed -e 's/^\s\+//' -e 's/\s\+$//' ; }
lower() { awk '{print tolower($0)}'; }
mkdir_p() {
  local d=$1
  if [[ $DRY_RUN -eq 1 ]]; then
    log INFO "DRY-RUN: mkdir -p $d"
    return 0
  fi
  mkdir -p -- "$d"
}

# Determine if xattr tools and fs support are available
init_xattr_support() {
  XATTR_AVAILABLE=0
  if command -v setfattr >/dev/null 2>&1 && command -v getfattr >/dev/null 2>&1; then
    # probe by creating a temp file in dest and tagging it
    local probe="${DEST}/.hardlinksync-probe-$$"
    mkdir -p -- "$DEST"
    : >"$probe"
    if setfattr -n user.hardlinksync -v 1 -- "$probe" >/dev/null 2>&1; then
      if getfattr -n user.hardlinksync -- "$probe" >/dev/null 2>&1; then
        XATTR_AVAILABLE=1
      fi
    fi
    rm -f -- "$probe" || true
  fi
  if [[ $XATTR_AVAILABLE -eq 0 ]]; then
    MANIFEST_FILE="${DEST}/.hardlinksync-manifest"
    : >"$MANIFEST_FILE" # ensure exists
  else
    MANIFEST_FILE=""
  fi
  if [[ $XATTR_AVAILABLE -eq 1 ]]; then
    log INFO "xattr tagging enabled"
  else
    log WARN "xattr not available; using manifest at ${MANIFEST_FILE}"
  fi
}

set_tag() {
  local target=$1
  if [[ $DRY_RUN -eq 1 ]]; then
    log INFO "DRY-RUN: tag $target"
    return 0
  fi
  if [[ $XATTR_AVAILABLE -eq 1 ]]; then
    # use -h so it works for symlinks as well
    setfattr -h -n user.hardlinksync -v 1 -- "$target" 2>/dev/null || true
  else
    # write relative path to manifest
    local rel
    rel="${target#${DEST}/}"
    # avoid duplicates
    if ! grep -Fqx -- "$rel" "$MANIFEST_FILE" 2>/dev/null; then
      echo "$rel" >>"$MANIFEST_FILE"
    fi
  fi
}

has_tag() {
  local target=$1
  if [[ $XATTR_AVAILABLE -eq 1 ]]; then
    getfattr -h -n user.hardlinksync -- "$target" >/dev/null 2>&1
  else
    local rel
    rel="${target#${DEST}/}"
    grep -Fqx -- "$rel" "$MANIFEST_FILE" >/dev/null 2>&1
  fi
}

remove_from_manifest() {
  local rel=$1
  [[ -z "$MANIFEST_FILE" ]] && return 0
  [[ ! -f "$MANIFEST_FILE" ]] && return 0
  if [[ $DRY_RUN -eq 1 ]]; then
    log INFO "DRY-RUN: manifest remove $rel"
    return 0
  fi
  # remove exact match line
  sed -i.bak -e "/^$(printf '%s' "$rel" | sed -e 's/[\^$.*/[]/\\&/g')$/d" "$MANIFEST_FILE" 2>/dev/null || true
  rm -f -- "$MANIFEST_FILE.bak" 2>/dev/null || true
}

is_cross_device() {
  local src_path=$1
  local dest_dir=$2
  if [[ $FORCE_CROSS_DEVICE -eq 1 ]]; then
    return 0 # report cross-device
  fi
  # compare st_dev numeric ids
  local sdev ddev
  sdev=$(stat -c %d -- "$src_path") || return 1
  ddev=$(stat -c %d -- "$dest_dir") || return 1
  if [[ "$sdev" != "$ddev" ]]; then
    return 0
  else
    return 1
  fi
}

ensure_parent_dir() {
  local path=$1
  local dir
  dir=$(dirname -- "$path")
  mkdir_p "$dir"
}

apply_retention() {
  if [[ ${RETENTION_ENABLED:-0} -eq 1 && ${RETENTION_DAYS:-0} -gt 0 ]]; then
    if [[ -d "$LOG_DIR" ]]; then
      find "$LOG_DIR" -type f -name "*.log" -mtime +"$RETENTION_DAYS" -print -delete 2>/dev/null || true
    fi
  fi
}

setup_logging_and_lock() {
  mkdir -p -- "$LOG_DIR"
  LOG_FILE="${LOG_DIR}/run-${RUN_ID}.log"
  log INFO "Logging to $LOG_FILE"
  apply_retention

  # lock key based on destination path
  local key
  key=$(printf '%s' "$DEST" | sha1sum | awk '{print $1}')
  LOCK_FILE="/tmp/hardlink-sync-${key}.lock"
  exec {LOCK_FD}>"$LOCK_FILE"
  if ! flock -n "$LOCK_FD"; then
    log WARN "Another instance is running for destination $DEST; exiting"
    exit 0
  fi
}

# -------------- Config parsing --------------
parse_json_config() {
  local cfg=$1
  if ! command -v jq >/dev/null 2>&1; then
    log ERROR "jq is required to parse JSON config. Install jq or provide env vars."
    exit 1
  fi
  local method cross excludes delay samefs cleanup dest cross_pol
  method=$(jq -r '.method // empty' "$cfg") || true
  cross_pol=$(jq -r '.cross_device_policy // empty' "$cfg") || true
  delay=$(jq -r '.delay_minutes // empty' "$cfg") || true
  samefs=$(jq -r '.same_filesystem // empty' "$cfg") || true
  cleanup=$(jq -r '.cleanup_enabled // empty' "$cfg") || true
  dest=$(jq -r '.destination // empty' "$cfg") || true

  if [[ -n "$method" && "$method" != "null" ]]; then METHOD=$(printf '%s' "$method" | lower); fi
  if [[ -n "$cross_pol" && "$cross_pol" != "null" ]]; then CROSS_POLICY=$(printf '%s' "$cross_pol" | lower); fi
  if [[ -n "$delay" && "$delay" != "null" ]]; then DELAY_MIN=$delay; fi
  if [[ -n "$samefs" && "$samefs" != "null" ]]; then SAME_FS=$([[ "$samefs" =~ ^(1|true|yes)$ ]] && echo 1 || echo 0); fi
  if [[ -n "$cleanup" && "$cleanup" != "null" ]]; then CLEANUP_ENABLED=$([[ "$cleanup" =~ ^(1|true|yes)$ ]] && echo 1 || echo 0); fi
  if [[ -n "$dest" && "$dest" != "null" ]]; then DEST="$dest"; fi

  # sources array
  mapfile -t SOURCES < <(jq -r '.sources[]? // empty' "$cfg")
  # excludes array
  mapfile -t EXCLUDES < <(jq -r '.excludes[]? // empty' "$cfg")

  # log retention options optional
  local re re_days
  re=$(jq -r '.log_retention_enabled // empty' "$cfg") || true
  re_days=$(jq -r '.log_retention_days // empty' "$cfg") || true
  if [[ -n "$re" && "$re" != "null" ]]; then RETENTION_ENABLED=$([[ "$re" =~ ^(1|true|yes)$ ]] && echo 1 || echo 0); fi
  if [[ -n "$re_days" && "$re_days" != "null" ]]; then RETENTION_DAYS="$re_days"; fi
}

parse_env_config() {
  # Sources
  if [[ ${#SOURCES[@]} -eq 0 ]]; then
    if [[ -n ${SYNC_SOURCES:-} ]]; then
      IFS=',' read -r -a SOURCES <<<"$SYNC_SOURCES"
    fi
  fi
  # Destination
  if [[ -z "$DEST" && -n ${SYNC_DESTINATION:-} ]]; then DEST="$SYNC_DESTINATION"; fi
  # Method
  if [[ -n ${SYNC_METHOD:-} ]]; then METHOD=$(printf '%s' "$SYNC_METHOD" | lower); fi
  # Cross policy
  if [[ -n ${SYNC_CROSS_DEVICE_POLICY:-} ]]; then CROSS_POLICY=$(printf '%s' "$SYNC_CROSS_DEVICE_POLICY" | lower); fi
  # Excludes
  if [[ ${#EXCLUDES[@]} -eq 0 && -n ${SYNC_EXCLUDES:-} ]]; then
    IFS=',' read -r -a EXCLUDES <<<"$SYNC_EXCLUDES"
  fi
  # Delay
  if [[ -n ${SYNC_DELAY_MINUTES:-} ]]; then DELAY_MIN="$SYNC_DELAY_MINUTES"; fi
  # Same FS
  if [[ -n ${SYNC_SAME_FILESYSTEM:-} ]]; then SAME_FS=$([[ "$SYNC_SAME_FILESYSTEM" =~ ^(1|true|yes)$ ]] && echo 1 || echo 0); fi
  # Cleanup
  if [[ -n ${SYNC_CLEANUP_ENABLED:-} ]]; then CLEANUP_ENABLED=$([[ "$SYNC_CLEANUP_ENABLED" =~ ^(1|true|yes)$ ]] && echo 1 || echo 0); fi
  # Logs retention
  if [[ -n ${SYNC_LOG_RETENTION_ENABLED:-} ]]; then RETENTION_ENABLED=$([[ "$SYNC_LOG_RETENTION_ENABLED" =~ ^(1|true|yes)$ ]] && echo 1 || echo 0); fi
  if [[ -n ${SYNC_LOG_RETENTION_DAYS:-} ]]; then RETENTION_DAYS="$SYNC_LOG_RETENTION_DAYS"; fi
}

validate_config() {
  if [[ -z "$DEST" ]]; then
    log ERROR "Destination not provided"
    exit 1
  fi
  if [[ ${#SOURCES[@]} -eq 0 ]]; then
    log ERROR "No sources provided"
    exit 1
  fi
  case "$METHOD" in
    hardlink|symlink|copy_preserve|copy_reflink_auto|move) ;;
    *) log ERROR "Unsupported method: $METHOD"; exit 1 ;;
  esac
  case "$CROSS_POLICY" in
    skip|fallback_copy|fallback_reflink_auto|move) ;;
    *) log ERROR "Unsupported cross_device_policy: $CROSS_POLICY"; exit 1 ;;
  esac
  mkdir -p -- "$DEST"
}

# -------------- Exclude handling --------------
should_exclude() {
  local rel=$1
  local pat
  for pat in "${EXCLUDES[@]-}"; do
    [[ -z "$pat" ]] && continue
    case "$rel" in
      $pat) return 0 ;;
      */$pat) return 0 ;;
    esac
  done
  return 1
}

# -------------- Operations --------------
perform_op() {
  local op=$1 src=$2 dst=$3
  local rc=0
  case "$op" in
    hardlink)
      if [[ $DRY_RUN -eq 1 ]]; then
        log INFO "DRY-RUN: ln -f -- '$src' '$dst'"
        return 0
      fi
      ln -f -- "$src" "$dst" || rc=$?
      ;;
    symlink)
      if [[ $DRY_RUN -eq 1 ]]; then
        log INFO "DRY-RUN: ln -sTf -- '$src' '$dst'"
        return 0
      fi
      ln -sTf -- "$src" "$dst" || rc=$?
      ;;
    copy_preserve)
      if [[ $DRY_RUN -eq 1 ]]; then
        log INFO "DRY-RUN: cp -fp --preserve=mode,timestamps -- '$src' '$dst'"
        return 0
      fi
      cp -fp --preserve=mode,timestamps -- "$src" "$dst" || rc=$?
      ;;
    copy_reflink_auto)
      if [[ $DRY_RUN -eq 1 ]]; then
        log INFO "DRY-RUN: cp -fp --reflink=auto --preserve=mode,timestamps -- '$src' '$dst'"
        return 0
      fi
      cp -fp --reflink=auto --preserve=mode,timestamps -- "$src" "$dst" || rc=$?
      ;;
    move)
      if [[ $DRY_RUN -eq 1 ]]; then
        log INFO "DRY-RUN: mv -f -- '$src' '$dst'"
        return 0
      fi
      mv -f -- "$src" "$dst" || rc=$?
      ;;
    *)
      log ERROR "Internal error: unknown op $op"; return 2 ;;
  esac
  return "$rc"
}

process_file() {
  local src_root=$1
  local file=$2
  local rel=$3
  local dst="$DEST/$rel"

  if should_exclude "$rel"; then
    [[ $VERBOSE -eq 1 ]] && log INFO "Excluded: $rel"
    return 0
  fi

  ensure_parent_dir "$dst"

  local op="$METHOD"
  local cross=1
  if [[ "$METHOD" == "hardlink" ]]; then
    if is_cross_device "$file" "$DEST"; then
      cross=0
      case "$CROSS_POLICY" in
        skip)
          log WARN "Cross-device detected for '$rel'; skipping per policy"
          return 0
          ;;
        fallback_copy)
          op="copy_preserve"
          log INFO "Cross-device for '$rel'; fallback to copy_preserve"
          ;;
        fallback_reflink_auto)
          op="copy_reflink_auto"
          log INFO "Cross-device for '$rel'; fallback to copy_reflink_auto"
          ;;
        move)
          op="move"
          log INFO "Cross-device for '$rel'; applying move policy (will remove source)"
          ;;
      esac
    fi
  fi

  perform_op "$op" "$file" "$dst"
  local rc=$?
  if [[ $rc -ne 0 ]]; then
    log ERROR "Operation $op failed for '$rel' (rc=$rc)"
    return $rc
  else
    if [[ $DRY_RUN -ne 1 ]]; then
      set_tag "$dst"
    fi
    log INFO "Synced '$rel' via $op"
  fi
}

# -------------- Cleanup --------------
prune_empty_upwards() {
  local start=$1
  local dir
  dir=$(dirname -- "$start")
  while [[ "$dir" != "$DEST" && -d "$dir" ]]; do
    # shellcheck disable=SC2012
    if [[ -z $(ls -A -- "$dir" 2>/dev/null) ]]; then
      if [[ $DRY_RUN -eq 1 ]]; then
        log INFO "DRY-RUN: rmdir '$dir'"
      else
        rmdir -- "$dir" 2>/dev/null || break
      fi
      dir=$(dirname -- "$dir")
    else
      break
    fi
  done
}

cleanup_tags() {
  if [[ $CLEANUP_ENABLED -ne 1 ]]; then return 0; fi
  log INFO "Starting cleanup of tagged items in $DEST"
  local candidates=()

  if [[ $XATTR_AVAILABLE -eq 1 ]]; then
    # enumerate all files and check tag
    while IFS= read -r -d '' f; do
      if has_tag "$f"; then
        candidates+=("$f")
      fi
    done < <(find "$DEST" -type f -print0)
  else
    # manifest lists relative paths
    if [[ -f "$MANIFEST_FILE" ]]; then
      while IFS= read -r rel; do
        [[ -z "$rel" ]] && continue
        candidates+=("$DEST/$rel")
      done <"$MANIFEST_FILE"
    fi
  fi

  local f rel nlink src_exists=0 s
  for f in "${candidates[@]-}"; do
    [[ -e "$f" ]] || continue
    rel="${f#${DEST}/}"
    nlink=$(stat -c %h -- "$f" 2>/dev/null || echo 1)
    src_exists=0
    for s in "${SOURCES[@]}"; do
      if [[ -e "$s/$rel" ]]; then src_exists=1; break; fi
    done
    if [[ $nlink -eq 1 || $src_exists -eq 0 ]]; then
      if [[ $DRY_RUN -eq 1 ]]; then
        log INFO "DRY-RUN: rm -f '$f' (nlink=$nlink, source_exists=$src_exists)"
      else
        rm -f -- "$f" || true
        remove_from_manifest "$rel"
        log INFO "Removed '$rel' during cleanup (nlink=$nlink, source_exists=$src_exists)"
      fi
      prune_empty_upwards "$f"
    fi
  done
}

# -------------- Main --------------
usage() {
  cat <<USAGE
Usage: $0 [--config file.json] [--dry-run]

Environment variables (fallbacks when JSON not provided):
  SYNC_SOURCES=src1,src2
  SYNC_DESTINATION=/path/to/dest
  SYNC_METHOD=hardlink|symlink|copy_preserve|copy_reflink_auto|move
  SYNC_CROSS_DEVICE_POLICY=skip|fallback_copy|fallback_reflink_auto|move
  SYNC_EXCLUDES=glob1,glob2
  SYNC_DELAY_MINUTES=N
  SYNC_SAME_FILESYSTEM=1|0
  SYNC_CLEANUP_ENABLED=1|0
  SYNC_LOG_RETENTION_ENABLED=1|0
  SYNC_LOG_RETENTION_DAYS=N

Testing helpers:
  FORCE_CROSS_DEVICE=1  # simulate a cross-device scenario for testing
USAGE
}

CONFIG_JSON_FILE=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --config)
      CONFIG_JSON_FILE="$2"; shift 2 ;;
    --dry-run)
      DRY_RUN=1; shift ;;
    -h|--help)
      usage; exit 0 ;;
    *)
      log ERROR "Unknown argument: $1"; usage; exit 1 ;;
  esac
done

if [[ -n ${SYNC_CONFIG_FILE:-} && -z "$CONFIG_JSON_FILE" ]]; then CONFIG_JSON_FILE="$SYNC_CONFIG_FILE"; fi
if [[ -n ${SYNC_CONFIG_JSON:-} && -z "$CONFIG_JSON_FILE" ]]; then
  # write to temp and parse
  tmpcfg="/tmp/sync-config-$$.json"
  printf '%s' "$SYNC_CONFIG_JSON" >"$tmpcfg"
  CONFIG_JSON_FILE="$tmpcfg"
fi

if [[ -n "$CONFIG_JSON_FILE" ]]; then
  if [[ ! -f "$CONFIG_JSON_FILE" ]]; then
    log ERROR "Config file not found: $CONFIG_JSON_FILE"
    exit 1
  fi
  parse_json_config "$CONFIG_JSON_FILE"
fi

parse_env_config
validate_config

setup_logging_and_lock

log INFO "Configuration: method=$METHOD cross_policy=$CROSS_POLICY delay_min=$DELAY_MIN same_fs=$SAME_FS cleanup=$CLEANUP_ENABLED sources=${SOURCES[*]} dest=$DEST dry_run=$DRY_RUN"

init_xattr_support

# Process each source
for SRC in "${SOURCES[@]}"; do
  if [[ ! -d "$SRC" ]]; then
    log WARN "Source is not a directory or does not exist: $SRC"
    continue
  fi
  log INFO "Scanning source: $SRC"
  # Build find command
  if [[ $SAME_FS -eq 1 ]]; then XDEV=(-xdev); else XDEV=(); fi
  if [[ ${DELAY_MIN:-0} -gt 0 ]]; then AGE=(-mmin "+${DELAY_MIN}"); else AGE=(); fi
  while IFS= read -r -d '' path; do
    rel="${path#${SRC}/}"
    process_file "$SRC" "$path" "$rel"
  done < <(find "$SRC" "${XDEV[@]}" -type f "${AGE[@]}" -print0)

done

cleanup_tags

exit 0
