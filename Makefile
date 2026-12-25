.PHONY: up

# Startar programmet. Installerar först om det inte redan är gjort.
up: .venv/bin/python
	./start.sh

.venv/bin/python:
	./install.sh
