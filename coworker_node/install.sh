#!/usr/bin/env bash
set -euo pipefail
INSTALL_DIR="${HOME}/.zonata-coworker"
VENV_DIR="${INSTALL_DIR}/venv"
mkdir -p "${INSTALL_DIR}" "${HOME}/zonata-workspace"
python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/pip" install --upgrade pip >/dev/null
"${VENV_DIR}/bin/pip" install -r "$(dirname "$0")/requirements.txt"
cp "$(dirname "$0")/agent.py" "${INSTALL_DIR}/agent.py"
echo "Installed to ${INSTALL_DIR} (no sudo/admin used)."
echo "Optional browser binary: ${VENV_DIR}/bin/playwright install chromium"
echo "Pair with: ${VENV_DIR}/bin/python ${INSTALL_DIR}/agent.py pair --server <URL> --code <PAIR_CODE> --workspace ${HOME}/zonata-workspace"
