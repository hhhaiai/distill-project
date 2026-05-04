.PHONY: install test smoke self-check web clean-smoke

PYTHON ?= python3
PORT ?= 8787
HOST ?= 127.0.0.1

install:
	$(PYTHON) -m pip install -r requirements.txt

test:
	$(PYTHON) -m unittest discover -s tests -v

smoke:
	$(PYTHON) scripts/distill.py --name Smoke --slug smoke-person --role colleague --mode hybrid --text "Smoke: first write an RFC, then verify with logs." --output-base /tmp/distill-project-smoke --dry-run

self-check:
	$(PYTHON) scripts/self_check.py

web:
	$(PYTHON) scripts/web.py --host $(HOST) --port $(PORT)

clean-smoke:
	rm -rf /tmp/distill-project-smoke
