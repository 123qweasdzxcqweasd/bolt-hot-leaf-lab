#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
tag=$(tr -d '\r\n' < image.ref)
[[ "$tag" =~ ^bolt-course:leaf9-[a-z0-9]+$ ]] || { echo 'Invalid image.ref'; exit 2; }
case "$(docker info --format '{{.OSType}}/{{.Architecture}}')" in
  linux/x86_64|linux/amd64) ;;
  *) echo 'Linux amd64 Docker required'; exit 2 ;;
esac
if [[ -f SHA256SUMS ]]; then
  sha256sum -c SHA256SUMS
fi
if ! docker image inspect "$tag" >/dev/null 2>&1; then
  [[ -f SHA256SUMS && -f nine-image.tar.gz ]] || { echo 'Build the image first'; exit 2; }
  docker image load -i nine-image.tar.gz
fi
img=$(docker image inspect --format '{{.Id}}' "$tag")
signature=$(docker image inspect --format '{{index .Config.Labels "io.bolt-lab.nine.runner"}}' "$img")
[[ "$signature" == '77fbcd4e87d703b76d9eca5783ba633138173e738d05b24ab4dc4783d53adbd2' ]] || { echo 'Wrong nine-case image'; exit 2; }
for arg in "$@"; do
  case "$arg" in
    --out|--out=*) echo 'Output path is managed by run-nine.sh'; exit 2 ;;
  esac
done
mkdir -p results
folder=$(mktemp -d "$PWD/results/run-XXXXXXXX")
printf 'Results: %s\nImage: %s\n' "$folder" "$img"
printf '%s\n' "$img" > "$folder/image-id.txt"
printf '%q ' "$tag" "$@" > "$folder/invocation.txt"
date -u +'%Y-%m-%dT%H:%M:%SZ' > "$folder/started-utc.txt"
cid=$(docker create --network none "$img" "$@")
echo "$cid" > "$folder/container-id.txt"
rc=0
docker start -a "$cid" 2>&1 | tee "$folder/terminal.log" || rc=$?
state=$(docker inspect "$cid" --format '{{.State.Status}} {{.State.ExitCode}}')
if ! docker cp "$cid:/results/." "$folder/"; then
  echo "Copy failed. Container retained: $cid"
  exit 3
fi
if [[ "$state" != 'exited 0' || "$rc" != 0 ]]; then
  echo "Failed: $state. Logs: $folder. Container retained: $cid"
  exit 4
fi
test -s "$folder/nine-status.json"
ok=0
for flag in NINE_OK QUICK_OK PARTIAL_OK; do
  if [[ -f "$folder/$flag" ]]; then
    echo "$flag $folder"
    ok=1
  fi
done
[[ "$ok" == 1 ]] || { echo "Missing completion marker. Container: $cid"; exit 5; }
docker rm "$cid" >/dev/null
