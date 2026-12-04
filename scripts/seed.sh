#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/../backend" && source .venv/bin/activate && python -m scripts.seed_sample_data "$@"
