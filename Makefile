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

BUNDLE   := .rendered/$(SITE)
COMPOSE  := $(if $(PROFILES),COMPOSE_PROFILES=$(PROFILES) )docker compose --project-directory $(BUNDLE)
REGISTRY := $(shell sed -n 's/^REGISTRY=//p' fleet.env)
# Image tag pinned in compose.yaml for a custom image, e.g. $(call tag,device-ethernetip) -> 1.0.0
tag       = $(shell grep -o '/$(1):[^" ]*' compose.yaml | head -1 | cut -d: -f2)

.PHONY: help run lint images render up sync ps check logs down clean

help:
	@echo "make run     lint, build the custom images and start site $(SITE)"
	@echo "make lint    check the repository (scripts/lint_fleet.py)"
	@echo "make images  build the custom images from $(PLATFORM) under the tags pinned in compose.yaml"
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
# checkout as it is now, under the names compose.yaml expects, so nothing is pulled for them.
images:
	@test -d $(PLATFORM) || { echo "ERROR: $(PLATFORM) not found; set PLATFORM=path/to/edgex-platform" >&2; exit 1; }
	docker build -t $(REGISTRY)/device-ethernetip:$(call tag,device-ethernetip) $(PLATFORM)/device-services/device-ethernetip
	docker build -t $(REGISTRY)/device-ascii-stream:$(call tag,device-ascii-stream) $(PLATFORM)/device-services/device-ascii-stream
	docker build -t $(REGISTRY)/edgex-config-sync:$(call tag,edgex-config-sync) $(PLATFORM)/config-sync
	docker build -t $(REGISTRY)/app-timescale-export:$(call tag,app-timescale-export) $(PLATFORM)/app-services/app-timescale-export

# Same bundle scripts/deploy.sh copies to /opt/edgex. A local secrets.env (gitignored) is added if present.
render:
	scripts/deploy.sh --render-only $(SITE)
	@if [ -f secrets.env ]; then install -m 600 secrets.env $(BUNDLE)/secrets.env; echo "added secrets.env"; fi

up: render
	$(COMPOSE) up -d --pull missing --remove-orphans
	@# eKuiper reads rules.json only at start: recreate it so the current file applies.
	@if $(COMPOSE) config --services | grep -qx rules-engine; then $(COMPOSE) up -d --no-deps --force-recreate rules-engine; fi
	@$(MAKE) --no-print-directory sync

# edgex-config-sync is a one-shot job: recreate it and wait for it to finish (it waits up to 120 s itself).
sync:
	$(COMPOSE) up -d --no-deps --force-recreate edgex-config-sync
	@for i in $$(seq 40); do \
	    s=$$(docker inspect -f '{{.State.Status}}:{{.State.ExitCode}}' edgex-config-sync); \
	    case $$s in exited:0) echo "edgex-config-sync: OK"; exit 0;; exited:*) docker logs --tail 30 edgex-config-sync; exit 1;; esac; \
	    sleep 4; \
	done; docker logs --tail 30 edgex-config-sync; echo "edgex-config-sync did not finish in time" >&2; exit 1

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
