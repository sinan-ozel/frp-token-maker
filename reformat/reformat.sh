#!/bin/bash
set -e

echo ""
echo "=========================================="
echo "Running Black (code formatter)..."
echo "=========================================="
black frp_token_maker/ tests/

echo ""
echo "=========================================="
echo "Running docformatter (docstring formatter)..."
echo "=========================================="
docformatter frp_token_maker/ tests/

echo ""
echo "=========================================="
echo "Running isort (import sorter)..."
echo "=========================================="
isort frp_token_maker/ tests/

echo ""
echo "=========================================="
echo "Formatting complete!"
echo "=========================================="
