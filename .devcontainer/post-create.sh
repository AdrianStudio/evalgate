#!/usr/bin/env bash
# Installs pinned uv and Task release archives into ~/.local/bin, then syncs the project.
# Each archive is checked against the SHA256 published in its release checksum file, so a
# tampered or replaced download fails the build instead of running.
set -euo pipefail

UV_VERSION="0.13.16"
UV_SHA256="26978cb79bfc8ce241cbe9d991003bd83a261c4e585d54c8a02901ee4783f806"
TASK_VERSION="v3.55.0"
TASK_SHA256="82ed42072d958476ee5da1619366bcc6bff06cc567eb1403e83be3b03a21dd03"
BIN_DIR="${HOME}/.local/bin"

# Only x86_64 checksums are pinned; Codespaces runs on x86_64.
if [[ "$(uname -m)" != "x86_64" ]]; then
  echo "post-create.sh supports x86_64 only, got $(uname -m)" >&2
  exit 1
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "${tmp_dir}"' EXIT
mkdir -p "${BIN_DIR}"
export PATH="${BIN_DIR}:${PATH}"

echo ">> Installing uv ${UV_VERSION}"
uv_archive="uv-x86_64-unknown-linux-gnu.tar.gz"
curl -fsSL -o "${tmp_dir}/${uv_archive}" \
  "https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/${uv_archive}"
echo "${UV_SHA256}  ${tmp_dir}/${uv_archive}" | sha256sum -c -
tar -xzf "${tmp_dir}/${uv_archive}" -C "${BIN_DIR}" --strip-components=1 \
  uv-x86_64-unknown-linux-gnu/uv uv-x86_64-unknown-linux-gnu/uvx

echo ">> Installing Task ${TASK_VERSION}"
task_archive="task_linux_amd64.tar.gz"
curl -fsSL -o "${tmp_dir}/${task_archive}" \
  "https://github.com/go-task/task/releases/download/${TASK_VERSION}/${task_archive}"
echo "${TASK_SHA256}  ${tmp_dir}/${task_archive}" | sha256sum -c -
tar -xzf "${tmp_dir}/${task_archive}" -C "${BIN_DIR}" task

echo ">> Tool versions"
uv --version
task --version

echo ">> uv sync"
uv sync

echo ">> Post-create complete"
