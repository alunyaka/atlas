ARG ATLAS_PYTHON_IMAGE=python:3.12-slim-bookworm
FROM ${ATLAS_PYTHON_IMAGE} AS python-base
ARG ATLAS_BUILD_MODE=public

# Select a single sources file for both commands. Bookworm also ships debian.sources.
RUN --mount=type=secret,id=apt_sources,target=/run/secrets/debian.sources \
    --mount=type=secret,id=apt_auth,target=/etc/apt/auth.conf \
    --mount=type=secret,id=proxy_ca,mode=0444 \
    set -eu; \
    set -- -o APT::Update::Error-Mode=any; \
    case "$ATLAS_BUILD_MODE" in \
      internal) \
        test -s /run/secrets/debian.sources || { echo 'Missing internal debian.sources' >&2; exit 1; }; \
        set -- "$@" -o Dir::Etc::sourcelist=/run/secrets/debian.sources -o Dir::Etc::sourceparts=-; \
        if [ -s /run/secrets/proxy_ca ]; then \
            set -- "$@" -o Acquire::https::CaInfo=/run/secrets/proxy_ca; \
        fi ;; \
      public) ;; \
      *) echo 'Unknown ATLAS_BUILD_MODE' >&2; exit 1 ;; \
    esac; \
    apt-get "$@" update; \
    apt-get "$@" install -y --no-install-recommends git openssh-client ca-certificates; \
    rm -rf /var/lib/apt/lists/*; \
    groupadd -g 10001 atlas; useradd --create-home -u 10001 -g atlas atlas; \
    install -d -m 0700 -o atlas -g atlas /data

WORKDIR /app
COPY requirements.txt .
RUN --mount=type=secret,id=proxy_ca \
    --mount=type=secret,id=pip_index \
    --mount=type=secret,id=pip_netrc,target=/root/.netrc \
    set -eu; \
    if [ "$ATLAS_BUILD_MODE" = internal ]; then \
        test -s /run/secrets/pip_index || { echo 'Missing internal pip-index' >&2; exit 1; }; \
        PIP_INDEX_URL="$(tr -d '\r' </run/secrets/pip_index)"; \
        case "$PIP_INDEX_URL" in \
          *@*|*'?'*|*'#'*|*[[:space:]]*) echo 'Use a single URL without credentials in pip-index' >&2; exit 1 ;; \
          https://?*) ;; \
          *) echo 'Expected an HTTPS URL in pip-index' >&2; exit 1 ;; \
        esac; \
        unset PIP_EXTRA_INDEX_URL PIP_FIND_LINKS PIP_TRUSTED_HOST PIP_NO_INDEX PIP_NO_BINARY; \
        export PIP_CONFIG_FILE=/dev/null PIP_INDEX_URL PIP_ONLY_BINARY=:all:; \
    fi; \
    if [ -s /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi; \
    python -m pip install --no-input --no-cache-dir --disable-pip-version-check -r requirements.txt

# BuildKit skips this stage for the ordinary server and demo. Only the SAML
# target needs the pinned wheels, including compatible lxml and xmlsec builds.
FROM python-base AS saml-packages
COPY plugins/ad_saml/requirements.txt /tmp/saml-requirements.txt
RUN --mount=type=secret,id=proxy_ca \
    --mount=type=secret,id=pip_index \
    --mount=type=secret,id=pip_netrc,target=/root/.netrc \
    set -eu; \
    if [ "$ATLAS_BUILD_MODE" = internal ]; then \
        test -s /run/secrets/pip_index || { echo 'Missing internal pip-index' >&2; exit 1; }; \
        PIP_INDEX_URL="$(tr -d '\r' </run/secrets/pip_index)"; \
        case "$PIP_INDEX_URL" in \
          *@*|*'?'*|*'#'*|*[[:space:]]*) echo 'Use a single URL without credentials in pip-index' >&2; exit 1 ;; \
          https://?*) ;; \
          *) echo 'Expected an HTTPS URL in pip-index' >&2; exit 1 ;; \
        esac; \
        unset PIP_EXTRA_INDEX_URL PIP_FIND_LINKS PIP_TRUSTED_HOST PIP_NO_INDEX PIP_NO_BINARY; \
        export PIP_CONFIG_FILE=/dev/null PIP_INDEX_URL; \
    fi; \
    if [ -s /run/secrets/proxy_ca ]; then export PIP_CERT=/run/secrets/proxy_ca; fi; \
    python -m pip install --no-input --no-cache-dir --disable-pip-version-check \
        --only-binary=:all: --no-deps --target /opt/atlas-saml -r /tmp/saml-requirements.txt

FROM python-base AS core
COPY --chown=10001:10001 tools/ tools/
COPY --chown=10001:10001 web/ web/
COPY --chown=10001:10001 Dockerfile compose.internal.yaml update-demo.sh setup-macos.sh ./
COPY --chown=10001:10001 docs/atlas-inventory.json docs/
COPY --chown=10001:10001 examples/ examples/
COPY --chown=10001:10001 tests/browser_lens.py tests/test_lens_catalog.py tests/test_lens_changes.py tests/test_lens_delivery.py tests/test_lens_packages.py tests/test_lens_scan.py tests/test_lens_schemas.py tests/test_lens_view.py tests/test_lens_background.py tests/test_lens_index_store.py tests/test_lens_indexer.py tests/test_lens_projections.py tests/test_catalog_benchmark.py tests/test_catalog_sql.py tests/test_incremental.py tests/test_index_process.py tests/test_large_graph.py tests/browser_unified.py tests/test_lens_organization.py tests/test_lens_project.py tests/test_lens_session.py tests/browser_architecture.py tests/browser_audit.py tests/browser_audit_demo.py tests/browser_canvas.py tests/browser_catalog.py tests/browser_company.py tests/browser_coverage.py tests/browser_dsl_v1.py tests/browser_explore.py tests/browser_features.py tests/browser_focus.py tests/browser_journeys.py tests/browser_navigation.py tests/browser_pipeline.py tests/browser_playback.py tests/browser_plugins.py tests/browser_recheck.py tests/browser_review.py tests/browser_settings.py tests/browser_smoke.py tests/browser_studio.py tests/test_administration.py tests/test_agent_cli.py tests/test_annotations.py tests/test_architecture.py tests/test_audit_api.py tests/test_company.py tests/test_comparison.py tests/test_demo_compose.py tests/test_demo_update.py tests/test_setup_macos.py tests/test_deviation.py tests/test_dsl_v1.py tests/test_evidence.py tests/test_example.py tests/test_impact.py tests/test_internal_build.py tests/test_inventory.py tests/test_javascript_links.py tests/test_levels.py tests/test_local_demo.py tests/test_manifest.py tests/test_markers.py tests/test_observations.py tests/test_pipeline.py tests/test_placements.py tests/test_playback.py tests/test_plugins.py tests/test_portable.py tests/test_recheck.py tests/test_reconcile.py tests/test_repo.py tests/test_requirements.py tests/test_results.py tests/test_risk_metrics.py tests/test_sample_links.py tests/test_self_demo.py tests/test_service.py tests/test_test_catalog.py tests/test_traces.py tests/test_validation.py tests/test_web.py tests/
USER 10001:10001
ENV ATLAS_HOME=/data HOME=/home/atlas PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:3000/healthz', timeout=3).close()"]
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--timeout", "120", "--bind", "0.0.0.0:3000", "tools.company:create_app()"]

FROM core AS saml
COPY --from=saml-packages /opt/atlas-saml/ /opt/atlas-saml/
COPY --chown=10001:10001 plugins/__init__.py plugins/
COPY --chown=10001:10001 plugins/ad_saml/__init__.py plugins/ad_saml/
ENV PYTHONPATH=/opt/atlas-saml
RUN python -c "import xmlsec, plugins.ad_saml; from onelogin.saml2.auth import OneLogin_Saml2_Auth"

# Plain docker build, compose.yaml and compose.demo.yaml all use this target.
FROM core AS runtime
