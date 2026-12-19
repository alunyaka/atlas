#!/bin/sh
# Run from a checkout of Atlas. Only the existing local demo may be stopped.
set -eu
CDPATH= cd "$(dirname "$0")"
export MSYS_NO_PATHCONV=1

abort_demo_update() { printf '%s\n' "$1" >&2; exit 1; }
project=${COMPOSE_PROJECT_NAME:-atlas-demo}
if [ "$#" -eq 2 ] && [ "$1" = -p ]; then
    project=$2
elif [ "$#" -ne 0 ]; then
    abort_demo_update 'Использование: sh update-demo.sh [-p ИМЯ_ПРОЕКТА]'
fi
case "$project" in
    ''|[!a-z0-9]*|*[!a-z0-9_-]*) abort_demo_update 'Недопустимое имя проекта Compose.' ;;
esac
if [ -n "${COMPOSE_FILE+x}${COMPOSE_PATH_SEPARATOR+x}${COMPOSE_ENV_FILES+x}${COMPOSE_PROFILES+x}${COMPOSE_COMPATIBILITY+x}${ATLAS_PYTHON_IMAGE+x}" ]; then
    abort_demo_update 'Уберите внешние настройки файлов и профилей Compose и ATLAS_PYTHON_IMAGE из окружения.'
fi

internal=false
if [ -e .atlas-build ] || [ -L .atlas-build ]; then
    internal=true
    [ ! -L .atlas-build ] || abort_demo_update 'Каталог .atlas-build не должен быть ссылкой.'
    for name in build.env debian.sources apt.auth.conf pip-index pip.netrc ca.pem; do
        [ -f ".atlas-build/$name" ] && [ ! -L ".atlas-build/$name" ] ||
            abort_demo_update 'Проверьте шесть файлов .atlas-build. Сборка из публичных источников отключена.'
    done
    # Never source a user's env file or print its contents.
    awk '
        { sub(/\r$/, "") }
        /^[[:space:]]*(#|$)/ { next }
        /^COMPOSE_FILE=compose\.demo\.yaml,compose\.internal\.yaml$/ { pair++; next }
        /^COMPOSE_PATH_SEPARATOR=,$/ { sep++; next }
        /^ATLAS_PYTHON_IMAGE=[[:alnum:]][[:alnum:]_.:\/@-]*$/ { image++; next }
        { bad=1 }
        END { exit (bad || pair!=1 || sep!=1 || image!=1) }
    ' .atlas-build/build.env || abort_demo_update 'Для демо нужен build.env из шаблона с compose.demo.yaml и compose.internal.yaml.'
fi
demo_compose() {
    if "$internal"; then
        docker compose -p "$project" --env-file .atlas-build/build.env -f compose.demo.yaml -f compose.internal.yaml "$@"
    else
        docker compose -p "$project" -f compose.demo.yaml "$@"
    fi
}

lock=${TMPDIR:-/tmp}/atlas-update-$project.lock
mkdir "$lock" 2>/dev/null || abort_demo_update "Обновление уже запущено или недоступна блокировка $lock."
restore=false
finish_demo_update() {
    result=$?
    trap - 0
    trap '' HUP INT TERM
    if "$restore"; then
        printf '%s\n' 'Запускаю сервис Atlas и проверяю готовность.'
        if ! demo_compose up -d --wait --no-build atlas; then
            printf '%s\n' "Не удалось запустить Atlas. Проверьте журналы Compose проекта $project." >&2
            result=1
        fi
    fi
    rmdir "$lock"
    exit "$result"
}
trap finish_demo_update 0
trap 'printf "%s\n" "Обновление прервано." >&2; exit 130' HUP INT TERM

volume=${project}_demo-data
labels=$(docker volume inspect --format '{{index .Labels "com.docker.compose.project"}}:{{index .Labels "com.docker.compose.volume"}}' "$volume") ||
    abort_demo_update "Нет тома демо $volume. Проверьте Docker и имя проекта (-p)."
[ "$labels" = "$project:demo-data" ] || abort_demo_update "Том $volume не принадлежит этому демо."
container=$(demo_compose ps -a -q atlas)
if [ -n "$container" ]; then
    mounted=$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$container")
    [ "$mounted" = "$volume" ] || abort_demo_update 'Контейнер использует другой том.'
    files=$(docker inspect --format '{{index .Config.Labels "com.docker.compose.project.config_files"}}' "$container")
    printf '%s\n' "$files" | awk -F, '
        { for (i=1; i<=NF; i++) sub(/^.*[\\\/]/,"",$i) }
        NR!=1 || $1!="compose.demo.yaml" || NF>2 || (NF==2 && $2!="compose.internal.yaml") { exit 1 }
    ' || abort_demo_update 'Установленное приложение использует другую конфигурацию Compose.'
    case "$files" in
        *,*) "$internal" || abort_demo_update 'Для установленного демо нужен каталог .atlas-build.' ;;
    esac
    port=$(docker inspect --format '{{range index .HostConfig.PortBindings "3000/tcp"}}{{.HostIp}}:{{.HostPort}}{{end}}' "$container")
    case "$port" in
        127.0.0.1:*) export ATLAS_DEMO_PORT=${ATLAS_DEMO_PORT:-${port#*:}} ;;
        *) abort_demo_update 'У демо нет штатного локального порта.' ;;
    esac
    days=$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$container" | sed -n 's/^ATLAS_RUN_RETENTION_DAYS=//p')
    interval=$(docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' "$container" | sed -n 's/^ATLAS_CATALOG_INTERVAL=//p')
    export ATLAS_CATALOG_INTERVAL=${ATLAS_CATALOG_INTERVAL:-${interval:-60}}
    export ATLAS_RUN_RETENTION_DAYS=${ATLAS_RUN_RETENTION_DAYS:-${days:-30}}
fi

printf '%s\n' "Собираю Atlas для проекта $project. Сервис пока не останавливается."
demo_compose build atlas || abort_demo_update 'Сборка не удалась. Сервис не останавливался.'
active=$(docker ps --no-trunc -q --filter "volume=$volume")
[ -z "$active" ] || [ "$active" = "$container" ] || abort_demo_update 'Том демо занят другим контейнером.'
demo_compose run --rm --no-deps -T -v "$volume:/data:ro" atlas sh -ec \
    'case "$ATLAS_CATALOG_INTERVAL" in ""|*[!0-9]*|??????*) exit 1 ;; esac
     test "$ATLAS_CATALOG_INTERVAL" -ge 5 && test "$ATLAS_CATALOG_INTERVAL" -le 86400 &&
     test -s /data/atlas.sqlite && test ! -L /data/atlas.sqlite && test ! -e /data/.demo-pending' ||
    abort_demo_update 'Не удалось подтвердить установленное демо. Проверьте том, завершение первичной настройки и ATLAS_CATALOG_INTERVAL (5–86400).'

restore=true
demo_compose stop atlas
demo_compose run --rm --no-deps atlas python -m tools.local_demo --update
