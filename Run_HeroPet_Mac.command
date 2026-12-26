#!/bin/bash
set -e
cd "$(dirname "$0")"

echo "========================================"
echo "  HeroPet - macOS Quick Launcher"
echo "========================================"

if ! command -v python3 >/dev/null 2>&1; then
    echo "[ERROR] Python 3 is not installed!"
    echo "Download Python from https://www.python.org/downloads/ or download HeroPet-macOS.zip from GitHub Releases."
    read -p "Press Enter to exit..."
    exit 1
fi

if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

echo "Installing / checking dependencies..."
./venv/bin/python -m pip install --quiet --upgrade pip
./venv/bin/python -m pip install --quiet -r requirements.txt
./venv/bin/python -m pip install --quiet pyobjc-framework-Quartz || true

echo "Starting HeroPet..."
nohup ./venv/bin/python main.py >/dev/null 2>&1 &
echo "HeroPet launched! You can close this Terminal window."
