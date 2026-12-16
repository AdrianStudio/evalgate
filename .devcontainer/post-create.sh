#!/usr/bin/env bash
# Post-create setup for the evalgate dev container.
# Installs pinned versions of uv and Task into ~/.local/bin, then syncs the project.
set -euo pipefail

UV_VERSION="0.13.16"
TASK_VERSION="v3.55.0"
BIN_DIR="${HOME}/.local/bin"

mkdir -p "${BIN_DIR}"
export PATH="${BIN_DIR}:${PATH}"

echo ">> Installing uv ${UV_VERSION}"
curl -LsSf "https://astral.sh/uv/${UV_VERSION}/install.sh" | env UV_NO_MODIFY_PATH=1 sh

echo ">> Installing Task ${TASK_VERSION}"
sh -c "$(curl --location --silent --show-error https://taskfile.dev/install.sh)" -- -d -b "${BIN_DIR}" "${TASK_VERSION}"

echo ">> Tool versions"
uv --version
task --version

echo ">> uv sync"
uv sync

echo ">> Post-create complete"
