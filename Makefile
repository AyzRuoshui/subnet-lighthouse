.PHONY: install test demo live clean

install:
	python -m pip install -e ".[chain,dev]"

test:
	python -m pytest -q

demo:
	python examples/mock_fleet.py & \
	sleep 2; \
	subnet-lighthouse scan --registry examples/mock-registry.json --allow-local \
		--samples 3 --out demo/mock --badge demo/mock/badge.svg || true

live:
	subnet-lighthouse scan --network finney --samples 2 --out demo/mainnet || true

clean:
	rm -rf demo lighthouse-report build dist *.egg-info .pytest_cache
