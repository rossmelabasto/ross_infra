.PHONY: tools check up test deploy backup gamedays grafana down

tools:    ## Install the pinned command line tools in ~/.local/bin
	scripts/install-tools.sh
check:    ## Every check that needs no cluster
	scripts/check.sh
	cloudflare/tests/import.sh
up:       ## Create the cluster with everything in it
	scripts/up.sh
test:     ## Check the running cluster: TLS, policies, restore, telemetry
	scripts/test-cluster.sh
deploy:   ## Release again
	scripts/deploy.sh
backup:   ## Back up PostgreSQL now and copy the file out of the cluster
	scripts/backup.sh
gamedays: ## Break things on purpose and measure
	python3 gamedays/run.py
grafana:  ## Open Grafana on http://127.0.0.1:13300
	KUBECONFIG=.local/kubeconfig kubectl --namespace observability port-forward --address 127.0.0.1 service/grafana 13300:3000
down:     ## Delete the cluster and its data
	scripts/down.sh
