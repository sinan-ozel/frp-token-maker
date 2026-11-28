#!/bin/bash
set -e

echo ""
echo "=========================================="
echo "Running Ruff (linter)..."
echo "=========================================="
ruff check ./frp_token_maker ./tests

echo ""
echo "=========================================="
echo "All linting steps completed!"
echo "=========================================="
