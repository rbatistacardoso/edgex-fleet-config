# Run one site's stack on THIS machine, exactly as a gateway would run it (no SSH, no firewall check).
# Deploying to real gateways stays in scripts/deploy.sh.
#
#   make run                                # lint + build images + start the default site
#   make run SITE=plant-a/area-packaging/ipc-01
#   make up PROFILES=rules,timescale        # also start optional services
#   make down                               # stop (keeps the database); make clean also deletes it
#
# Variables: SITE (folder under sites/), PLATFORM (edgex-platform checkout used to build the custom
# images), PROFILES (overrides COMPOSE_PROFILES from fleet.env for this run).

SITE     ?= dat/proton/control-cabinet
PLATFORM ?= ../edgex-platform
PROFILES ?=

BUNDLE        := .rendered/$(SITE)
COMPOSE       := $(if $(PROFILES),COMPOSE_PROFILES=$(PROFILES) )docker compose --project-directory $(BUNDLE)
REGISTRY      := $(shell sed -n 's/^REGISTRY=//p' fleet.env)
STACK_VERSION := $(shell sed -n 's/^STACK_VERSION=//p' fleet.env)

.PHONY: help run lint images render up sync ps check logs down clean

help:
	@echo "make run     lint, build the custom images and start site $(SITE)"
	@echo "make lint    check the repository (scripts/lint_fleet.py)"
	@echo "make images  build the custom images from $(PLATFORM) under STACK_VERSION from fleet.env"
	@echo "make render  build the gateway bundle in $(BUNDLE)/"
	@echo "make up      render and start the stack, then register profiles and devices"
	@echo "make sync    re-register devices.yaml and profiles/ (after editing them: make render sync)"
	@echo "make ps      list the containers"
	@echo "make check   ask core-metadata which devices are registered"
	@echo "make logs    follow the logs (one service: make logs SERVICE=device-modbus)"
	@echo "make down    stop the stack, keeping the EdgeX database"
	@echo "make clean   stop the stack and delete the database and $(BUNDLE)/"

run: lint images up

lint:
	python3 scripts/lint_fleet.py

# On a gateway these images come from $(REGISTRY). Here they are built from the edgex-platform
# checkout as it is now, under the STACK_VERSION tag in fleet.env, so nothing is pulled for them.
images:
	@test -d $(PLATFORM) || { echo "ERROR: $(PLATFORM) not found; set PLATFORM=path/to/edgex-platform" >&2; exit 1; }
	docker build --build-arg VERSION=$(STACK_VERSION) -t $(REGISTRY)/device-ethernetip:$(STACK_VERSION) $(PLATFORM)/device-services/device-ethernetip
	docker build --build-arg VERSION=$(STACK_VERSION) -t $(REGISTRY)/device-ascii-stream:$(STACK_VERSION) $(PLATFORM)/device-services/device-ascii-stream
	docker build --build-arg VERSION=$(STACK_VERSION) -t $(REGISTRY)/edgex-config-sync:$(STACK_VERSION) $(PLATFORM)/config-sync
	docker build --build-arg VERSION=$(STACK_VERSION) -t $(REGISTRY)/app-timescale-export:$(STACK_VERSION) $(PLATFORM)/app-services/app-timescale-export

# Same bundle scripts/deploy.sh copies to /opt/edgex. A local secrets.env (gitignored) is added if present.
render:
	scripts/deploy.sh --render-only $(SITE)
	@if [ -f secrets.env ]; then install -m 600 secrets.env $(BUNDLE)/secrets.env; echo "added secrets.env"; fi

up: render
	$(COMPOSE) up -d --pull missing --remove-orphans
	@# Exporters overwrite core-keeper on start (-o) and eKuiper reads rules.json on start: recreate so edits apply.
	$(COMPOSE) up -d --no-deps --force-recreate app-mqtt-export
	@for opt in app-timescale-export rules-engine; do \
	    if $(COMPOSE) config --services | grep -x "$$opt" >/dev/null; then $(COMPOSE) up -d --no-deps --force-recreate "$$opt"; fi; \
	done
	@$(MAKE) --no-print-directory sync

# edgex-config-sync is a one-shot job on profile "sync": run it synchronously (it waits up to 120 s itself).
sync:
	$(COMPOSE) --profile sync run --rm --no-deps edgex-config-sync
	@echo "edgex-config-sync: OK"

ps:
	$(COMPOSE) ps -a

check:
	curl -fsS http://127.0.0.1:59881/api/v3/ping; echo
	curl -fsS 'http://127.0.0.1:59881/api/v3/device/all?limit=-1' \
	    | python3 -c 'import sys,json; [print(d["name"], "->", d["serviceName"], d["operatingState"]) for d in json.load(sys.stdin).get("devices") or []]'

logs:
	$(COMPOSE) logs -f $(SERVICE)

down:
	$(COMPOSE) down

clean:
	$(COMPOSE) down -v
	rm -rf $(BUNDLE)
