PYTHON ?= python3
# Do not paste untrusted task text into the shell recipe or re-expand it in make.
override TASK_LITERAL := $(value TASK)
unexport TASK
export TASK_LITERAL
.PHONY: test run
test:
	$(PYTHON) -m unittest discover -s tests -v
run:
	@if [ -n "$$TASK_LITERAL" ]; then $(PYTHON) agent.py --task "$$TASK_LITERAL"; else $(PYTHON) agent.py; fi
