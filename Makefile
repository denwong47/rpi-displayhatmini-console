SERVICE := rpi-displayhatmini-console

.DEFAULT_GOAL := help
.PHONY: help install uninstall restart status logs

help: ## Show this help
	@awk -F ':.*## ' '/^[a-z]+:.*## / { printf "  %-10s %s\n", $$1, $$2 }' Makefile

install: ## Install or upgrade the service, and start it (needs sudo)
	@bash scripts/install.sh

uninstall: ## Remove the service; PURGE=1 also removes its settings (needs sudo)
	@PURGE="$(PURGE)" bash scripts/uninstall.sh

restart: ## Restart the service, e.g. after changing settings (needs sudo)
	@systemctl restart $(SERVICE)

status: ## Show whether the service is running
	@systemctl status $(SERVICE) --no-pager

logs: ## Follow the service's log
	@journalctl -u $(SERVICE) -f
