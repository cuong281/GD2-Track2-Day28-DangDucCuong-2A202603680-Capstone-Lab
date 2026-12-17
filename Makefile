# Chạy bằng Git Bash trên Windows
SHELL := bash
PROFILES ?= core data agents obs
COMPOSE := docker compose -f compose/docker-compose.yml --env-file .env --env-file .llm.env $(foreach p,$(PROFILES),--profile $(p))

.PHONY: env models up test verify stop status
env:      ; @bash scripts/init-env.sh
models:   ; @bash scripts/models.sh
up: env models
	$(COMPOSE) up -d postgres
	@bash scripts/wait-healthy.sh 180
	@bash scripts/migrate.sh
	@bash scripts/load_data.sh
	$(COMPOSE) up -d litellm
	@bash scripts/wait-healthy.sh 420
	@bash scripts/litellm-keys.sh
	$(COMPOSE) up -d
	@bash scripts/wait-healthy.sh 600
test:     ; @python tests/acceptance/run.py
verify:   ; @bash scripts/cp1-check.sh && bash scripts/cp2-check.sh && python scripts/cp3-check.py && python scripts/cp4-check.py
stop:     ; $(COMPOSE) stop
status:   ; $(COMPOSE) ps
