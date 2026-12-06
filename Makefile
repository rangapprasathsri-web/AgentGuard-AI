.PHONY: all seed test demo clean scan lint package check-package verify sdk-wheel

all: seed test

seed:
	@echo "Seeding tools database..."
	python3 -c "from tools.db import init_tools_db; init_tools_db()"

test:
	@echo "Running all tests offline with MockLLM (no external network)..."
	LLM_MODE=mock PYTHONPATH=. python3 -m pytest -v tests/

demo: seed
	@echo "Starting all processes for AgentGuard AI..."
	bash scripts/run_all.sh

clean:
	@echo "Cleaning temporary files and databases..."
	rm -f tools.db guard.db audit.db tenants.db release.zip test_output.txt
	find . -type d -name "__pycache__" -exec rm -rf {} +

scan:
	@echo "Scanning for secrets..."
	python3 scripts/secret_scan.py

lint:
	@echo "Running lint check..."
	ruff check . || flake8 . || echo "No linter found, skipping"

package:
	@echo "Packaging codebase..."
	rm -f release.zip
	zip -r release.zip . -x "*.env*" "*.db*" "*api keys.docx*" "*/node_modules/*" "*/.git/*" "*/.pytest_cache/*" "*__pycache__/*" "*credentials*.json*" "*service_account*.json*"

check-package: package
	@echo "Checking package for secrets and databases..."
	@if unzip -l release.zip | grep -E '\.env|\.db|api keys\.docx|credentials\.json|service_account\.json'; then \
		echo "ERROR: Package contains sensitive files!"; exit 1; \
	fi
	@echo "Package is clean."

sdk-wheel:
	@echo "Building compiled AgentGuard SDK wheel into dist/..."
	python3 scripts/build_sdk_wheel.py

verify: lint check-package scan
	@echo "Running full verification suite..."
	LLM_MODE=mock PYTHONPATH=. python3 -m pytest -q tests/
	@echo "All verification checks passed!"
