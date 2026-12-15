#!/usr/bin/env bash
# Run a prebuilt image. Experimental binaries stay on Docker's Linux filesystem.
set -euo pipefail

release_dir=$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
image=bolt-course:hot-leaf-20261212
archive="$release_dir/bolt-hot-leaf-image.tar.gz"

command -v docker >/dev/null || { echo 'Docker CLI is missing. Install/start Docker in WSL2 first.' >&2; exit 2; }
server_platform=$(docker info --format '{{.OSType}}/{{.Architecture}}') || {
  echo 'Docker server is unavailable. Start Docker, or use sudo if your account has no Docker access.' >&2
  exit 2
}
case "$server_platform" in
  linux/x86_64|linux/amd64) ;;
  *) echo "Native Linux amd64 Docker server required; found $server_platform. ARM emulation is outside this experiment." >&2; exit 2 ;;
esac

expected_archive_sha=$(awk 'NR==1 {print $1}' "$release_dir/SHA256SUMS")
engine_id=$(docker info --format '{{.ID}}')
actual_id=$(docker image ls --no-trunc --quiet --filter "reference=$image")
receipt_path="$release_dir/.local-image-receipt.txt"
receipt=''
if [[ -f "$receipt_path" ]]; then receipt=$(tr -d '\r\n' < "$receipt_path"); fi
if [[ -z "$actual_id" || -z "$engine_id" || "$receipt" != "$engine_id $expected_archive_sha $actual_id" ]]; then
  test -f "$archive" || { echo "Missing $archive" >&2; exit 2; }
  (cd -- "$release_dir" && sha256sum --check SHA256SUMS)
  docker image load --input "$archive"
  actual_id=$(docker image inspect --format '{{.Id}}' "$image")
  loaded_platform=$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")
  scope=$(docker image inspect --format '{{index .Config.Labels "io.bolt-lab.scope"}}' "$image")
  revision=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")
  [[ "$loaded_platform" == linux/amd64 && "$scope" == hot-leaf-packing-prototype && "$revision" == 7f77fa55566f0b105a5c37e9356fb3bd99523dbd ]] || {
    echo 'Loaded archive does not contain the expected amd64 optimization image.' >&2; exit 2;
  }
  printf '%s' "$engine_id $expected_archive_sha $actual_id" > "$receipt_path"
fi

job="bolt-experiment-$(date -u +%Y%m%dT%H%M%S)-$$"
destination="$release_dir/results/$job"
mkdir -p -- "$destination"
printf 'Image: %s\nDocker platform: %s\nContainer: %s\n' "$actual_id" "$server_platform" "$job"
run_status=0
docker run --name "$job" --network none "$image" "$@" || run_status=$?
# Copy only after timing: output paths on Windows drives do not host measured ELFs.
if ! docker cp "$job:/results/." "$destination/"; then
  echo "Could not export results. Container $job was retained for recovery." >&2
  exit 3
fi
docker rm "$job" >/dev/null
printf 'Exported results: %s\nContainer exit: %s\n' "$destination" "$run_status"
if [[ "$run_status" != 0 ]]; then
  echo 'Experiment failed. Inspect run-status.json and the corresponding logs.' >&2
  exit "$run_status"
fi
marker=$(find "$destination" -type f -name REPRODUCE_OK -print -quit)
if [[ -z "$marker" ]]; then
  echo 'Missing completion marker; this run must not be treated as successful.' >&2
  exit 4
fi
echo 'Experiment completed. Read results.csv, policy.json and the design document.'
