#!/bin/sh
# Prepare a local Docker engine for Atlas. Only --start creates containers.
set -eu

fail() {
    printf '%s\n' "$1" >&2
    exit 1
}

usage() {
    printf '%s\n' 'sh setup-macos.sh [--start]' \
        'Без параметров — подготовить и проверить Docker на Mac.' \
        '--start — также собрать Atlas и настроить локальное демо.'
}

check_options() {
    start=false
    case "$#:${1:-}" in
        0:) ;;
        1:--start) start=true ;;
        1:--help|1:-h) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
    [ "$(uname -s)" = Darwin ] || fail 'Этот скрипт предназначен для macOS. См. раздел «Демо за две команды» в README.'
    CDPATH= cd "$(dirname "$0")"
    [ -f compose.demo.yaml ] || fail 'Рядом со скриптом нужен compose.demo.yaml. Распакуйте весь архив Atlas.'

    # Do not contact a different host or builder, even for the readiness check.
    [ -z "${DOCKER_HOST:-}${BUILDKIT_HOST:-}${BUILDX_BUILDER:-}" ] ||
        fail 'Заданы DOCKER_HOST, BUILDKIT_HOST или BUILDX_BUILDER. Для локального демо откройте терминал без этих переменных.'
    # A shell used for the server may still have the server's Compose settings.
    unset COMPOSE_FILE COMPOSE_ENV_FILES COMPOSE_PATH_SEPARATOR COMPOSE_PROFILES COMPOSE_PROJECT_NAME
    unset COMPOSE_REMOVE_ORPHANS COMPOSE_COMPATIBILITY
    export COMPOSE_DISABLE_ENV_FILE=1
    internal=false
    if [ -e .atlas-build ] || [ -L .atlas-build ]; then
        internal=true
        [ ! -L .atlas-build ] || fail '.atlas-build не должен быть ссылкой.'
        for file in build.env debian.sources apt.auth.conf pip-index pip.netrc ca.pem; do
            [ -f ".atlas-build/$file" ] && [ ! -L ".atlas-build/$file" ] ||
                fail 'Неполный каталог .atlas-build. Проверьте шесть файлов по docs/internal-build.md.'
        done
        [ -s .atlas-build/debian.sources ] && [ -s .atlas-build/pip-index ] &&
            [ -f compose.internal.yaml ] && [ ! -L compose.internal.yaml ] ||
            fail 'Проверьте debian.sources, pip-index и compose.internal.yaml. Публичная сборка отключена.'
        # Match the demo template without sourcing shell code or printing credentials.
        awk '
            { sub(/\r$/, "") }
            /^[[:space:]]*(#|$)/ { next }
            /^COMPOSE_FILE=compose\.demo\.yaml,compose\.internal\.yaml$/ { pair++; next }
            /^COMPOSE_PATH_SEPARATOR=,$/ { sep++; next }
            /^ATLAS_PYTHON_IMAGE=[[:alnum:]][[:alnum:]_.:\/@-]*$/ { image++; next }
            { bad=1 }
            END { exit (bad || pair!=1 || sep!=1 || image!=1) }
        ' .atlas-build/build.env || fail 'Проверьте .atlas-build/build.env по шаблону для демо в deploy/internal.example.'
        unset ATLAS_PYTHON_IMAGE
    fi
}

check_options "$@"
desktop=/Applications/Docker.app
[ ! -d "$HOME/Applications/Docker.app" ] || desktop=$HOME/Applications/Docker.app
# Docker Desktop also supports a per-user installation without system symlinks.
PATH="$PATH:$HOME/.docker/bin:$desktop/Contents/Resources/bin:/opt/homebrew/bin:/usr/local/bin"
export PATH

install_formula() {
    if "$internal"; then
        fail "Подготовьте $1 через разрешённые источники. При наличии .atlas-build автоматическая установка через Homebrew отключена."
    fi
    command -v brew >/dev/null 2>&1 ||
        fail "Для установки $1 нужен Homebrew (https://brew.sh) или Docker Desktop. Затем повторите команду."
    printf 'Устанавливаю %s через Homebrew.\n' "$1"
    brew install "$1" || fail "Homebrew не смог установить $1. Исправьте ошибку выше и повторите команду."
}

check_context() {
    ctx=$(docker context show) || fail 'Не удалось определить контекст Docker. Проверьте docker context ls.'
    endpoint=$(docker context inspect "$ctx" --format '{{.Endpoints.docker.Host}}') ||
        fail 'Не удалось проверить адрес Docker. Проверьте docker context ls.'
    case "$endpoint" in
        unix:///*) ;;
        *) fail 'Выбран нелокальный Docker. Выберите локальный контекст в docker context ls и повторите команду.' ;;
    esac
}

plugin_path() {
    command -v "docker-$1" 2>/dev/null && return 0
    if [ -x "$desktop/Contents/Resources/cli-plugins/docker-$1" ]; then
        printf '%s\n' "$desktop/Contents/Resources/cli-plugins/docker-$1"
        return 0
    fi
    command -v brew >/dev/null 2>&1 || return 1
    prefix=$(brew --prefix "docker-$1" 2>/dev/null) || return 1
    [ -x "$prefix/bin/docker-$1" ] || return 1
    printf '%s\n' "$prefix/bin/docker-$1"
}

ensure_plugin() {
    if docker "$1" version >/dev/null 2>&1; then return; fi
    plugins=${DOCKER_CONFIG:-"$HOME/.docker"}/cli-plugins
    link=$plugins/docker-$1
    if [ -e "$link" ] || [ -L "$link" ]; then
        fail "Docker не видит $1. Проверьте существующий файл или ссылку $link. Скрипт сохранит её."
    fi
    if ! binary=$(plugin_path "$1"); then
        install_formula "docker-$1"
        if docker "$1" version >/dev/null 2>&1; then return; fi
        binary=$(plugin_path "$1") || fail "Homebrew не нашёл исполняемый файл docker-$1."
    fi
    mkdir -p "$plugins"
    ln -s "$binary" "$link" || fail "Не удалось создать ссылку $link."
    docker "$1" version >/dev/null || fail "Проверьте установку командой docker $1 version."
}

start_engine() {
    if DOCKER_CONTEXT="$ctx" docker info >/dev/null 2>&1; then return; fi
    case "$ctx" in
        desktop-linux) engine=desktop ;;
        colima) engine=colima ;;
        default)
            if [ -d "$desktop" ]; then engine=desktop; else engine=colima; fi ;;
        *) fail "Локальный контекст $ctx недоступен. Запустите его движок и повторите команду." ;;
    esac
    if [ "$engine" = desktop ]; then
        [ -d "$desktop" ] || fail 'Docker Desktop не найден. Проверьте установку и docker context ls.'
        printf '%s\n' 'Запускаю Docker Desktop. При первом запуске завершите настройку в его окне.'
        open -g "$desktop" || fail 'Не удалось открыть Docker Desktop.'
    else
        command -v colima >/dev/null 2>&1 || install_formula colima
        printf '%s\n' 'Запускаю Colima. Первая загрузка виртуальной машины может занять несколько минут.'
        colima start --activate=false --save-config=false ||
            fail 'Не удалось запустить Colima. Проверьте colima status.'
        export DOCKER_CONTEXT=colima
    fi
    # Re-check the socket after engine startup, before talking to the new daemon.
    remaining=60
    while [ "$remaining" -gt 0 ]; do
        check_context
        if DOCKER_CONTEXT="$ctx" docker info >/dev/null 2>&1; then return; fi
        remaining=$((remaining - 1))
        sleep 2
    done
    fail 'Docker не ответил за две минуты. Проверьте docker context ls и значение DOCKER_CONTEXT.'
}

check_builder() {
    export DOCKER_CONTEXT="$ctx" BUILDX_BUILDER="$ctx" DOCKER_BUILDKIT=1
    # Do not let a saved remote builder with the same name shadow the Docker context.
    BUILDX_CONFIG=$(mktemp -d "${TMPDIR:-/tmp}/atlas-buildx.XXXXXXXX")
    export BUILDX_CONFIG
    trap 'rm -rf "$BUILDX_CONFIG"' 0
    report=$(docker buildx inspect "$ctx" --bootstrap) ||
        fail 'BuildKit недоступен. Проверьте docker buildx ls и состояние локального движка.'
    # Buildx may exit successfully even if the node reports an error.
    printf '%s\n' "$report" | awk '
        $1 == "Driver:" && $2 == "docker" { local_driver=1 }
        $1 == "Status:" && $2 == "running" { ready=1 }
        $1 == "Error:" { failed=1 }
        END { exit (!local_driver || !ready || failed) }
    ' || fail 'Локальный сборщик BuildKit не готов. Проверьте docker buildx ls.'
}

prepare_docker() {
    command -v docker >/dev/null 2>&1 || install_formula docker
    check_context
    ensure_plugin compose
    ensure_plugin buildx
    DOCKER_CONTEXT="$ctx" docker compose up --help | grep -Eq -- '(^|[[:space:]])--wait([[:space:]]|$)' ||
        fail 'Обновите Docker Compose. Для запуска Atlas требуется поддержка up --wait.'
    start_engine
    check_builder
    if [ "$ctx" = colima ]; then
        printf '%s\n' 'Для команд Docker вне скрипта в этом терминале выполните export DOCKER_CONTEXT=colima'
    fi
    printf 'Docker готов. Контекст %s, Compose и BuildKit проверены.\n' "$ctx"
}

demo_compose() {
    if "$internal"; then
        docker compose -p atlas-demo --env-file .atlas-build/build.env -f compose.demo.yaml -f compose.internal.yaml "$@"
    else
        docker compose -p atlas-demo -f compose.demo.yaml "$@"
    fi
}

check_demo_container() {
    # "compose down" normally keeps the volume. Check it even without a container.
    volume=atlas-demo_demo-data
    volumes=$(docker volume ls -q --filter "name=$volume")
    if printf '%s\n' "$volumes" | grep -qx "$volume"; then
        labels=$(docker volume inspect --format '{{index .Labels "com.docker.compose.project"}}:{{index .Labels "com.docker.compose.volume"}}' "$volume")
        [ "$labels" = atlas-demo:demo-data ] || fail "Том $volume не принадлежит демо Atlas. Запуск отменён."
    fi
    container=$(demo_compose ps -a -q atlas)
    [ -n "$container" ] || return 0
    # Never recreate a server container or silently switch an internal build to public.
    origin=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}|{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$container")
    [ "${origin##*|}" = "$volume" ] || fail 'Контейнер atlas-demo использует другой том. Запуск отменён.'
    files=${origin%|*}
    printf '%s\n' "$files" | awk -F, '
        { for (i=1; i<=NF; i++) sub(/^.*\//,"",$i) }
        NR!=1 || $1!="compose.demo.yaml" || NF>2 || (NF==2 && $2!="compose.internal.yaml") { exit 1 }
    ' || fail 'Контейнер atlas-demo использует другую конфигурацию Compose. Запуск отменён.'
    case "$files" in
        *,*) "$internal" || fail 'Для установленного демо восстановите настройки .atlas-build.' ;;
    esac
}

start_demo() {
    check_demo_container
    demo_compose up -d --build --wait || fail 'Сборка или запуск Atlas завершились ошибкой. Проверьте вывод Docker выше.'
    demo_compose exec atlas python -m tools.local_demo
    printf 'Откройте http://127.0.0.1:%s/ и войдите под именем demo.\n' "${ATLAS_DEMO_PORT:-3001}"
}

prepare_docker
if "$start"; then
    start_demo
else
    printf '%s\n' 'Для запуска Atlas выполните sh setup-macos.sh --start'
fi
