#!/usr/bin/env bash
# Roda uma vez, dentro do container frappe (o instalar.sh chama). Monta o bench nas versões fixas
# de versoes.env, aplica a série núcleo conferindo a árvore, instala o mm_builder e cria o site.
# Depois de pronto grava a marca .kit; rodar de novo não faz nada.
set -euo pipefail
KIT=/workspace
# shellcheck source=versoes.env
. "$KIT/versoes.env"
: "${SITE:?}" "${ADMIN_PASSWORD:?}" "${MYSQL_ROOT_PASSWORD:?}"
FUSO_HORARIO=${FUSO_HORARIO:-America/Sao_Paulo}
B=/home/frappe/frappe-bench
MARCA=$B/.kit

passo() { printf '\n== %s %s\n' "$(date +%H:%M:%S)" "$*"; }
erro() {
	printf 'ERRO: %s\n' "$*" >&2
	exit 1
}

if [ -f "$MARCA" ]; then
	echo "bench já criado: $(cat "$MARCA")"
	exit 0
fi
[ ! -e "$B" ] || erro "$B ficou de uma tentativa interrompida. Para recomeçar do zero: docker compose down -v (apaga o banco e o bench DESTE projeto) e rode ./instalar.sh de novo"

registra_app() { # uma app por linha em sites/apps.txt; o arquivo do bench novo vem sem \n no fim
	grep -qx "$1" sites/apps.txt && return 0
	[ -z "$(tail -c1 sites/apps.txt)" ] || echo >> sites/apps.txt
	echo "$1" >> sites/apps.txt
}

"$PYTHON" -c 'import sys, zoneinfo; zoneinfo.ZoneInfo(sys.argv[1])' "$FUSO_HORARIO" 2> /dev/null ||
	erro "FUSO_HORARIO '$FUSO_HORARIO' não existe na base de fusos (use o nome IANA, ex.: America/Sao_Paulo)"

serie() { grep -vE '^[[:space:]]*(#|$)' "$1/SERIE" | awk '{print $1}'; }

aplica_serie() { # $1 app clonado na tag, $2 pasta da série no kit. Confere BASE antes e ARVORE depois.
	local app=$1 dir=$2 p n=0
	[ "$(git -C "$app" rev-parse HEAD)" = "$(tr -d '[:space:]' < "$dir/BASE")" ] ||
		erro "$app: a tag não é o commit de $dir/BASE"
	for p in $(serie "$dir"); do
		git -C "$app" apply --index --binary "$dir/$p" || erro "$p não aplicou sobre a tag"
		n=$((n + 1))
	done
	[ "$(git -C "$app" write-tree)" = "$(tr -d '[:space:]' < "$dir/ARVORE")" ] ||
		erro "$app: a árvore depois da série difere de $dir/ARVORE"
	git -C "$app" -c user.name=kit -c user.email=kit@localhost commit -qm "série núcleo do kit ($n patches)"
	echo "$app: $n patches aplicados, árvore conferida"
}

passo "bench init: Frappe $FRAPPE_TAG, Python $PYTHON"
cd /home/frappe
bench init frappe-bench --frappe-branch "$FRAPPE_TAG" --python "$PYTHON" \
	--skip-redis-config-generation --no-backups
cd "$B"
bench set-mariadb-host mariadb
bench set-redis-cache-host redis://redis:6379
bench set-redis-queue-host redis://redis:6379
bench set-redis-socketio-host redis://redis:6379

passo "série núcleo do Frappe"
aplica_serie apps/frappe "$KIT/patches/frappe"

passo "Builder $BUILDER_TAG"
git clone -q -c advice.detachedHead=false --depth 1 --branch "$BUILDER_TAG" --origin upstream \
	https://github.com/frappe/builder apps/builder
aplica_serie apps/builder "$KIT/patches/builder"
git -C apps/builder submodule update --init --depth 1 || git -C apps/builder submodule update --init
uv pip install --quiet --python env/bin/python -e apps/builder
registra_app builder
(cd apps/builder && yarn install --frozen-lockfile)
bench build --app builder

passo "mm_builder (teste A/B)"
cp -r "$KIT/apps/mm_builder" apps/mm_builder
uv pip install --quiet --python env/bin/python -e apps/mm_builder
registra_app mm_builder
bench build --app mm_builder

passo "site $SITE"
bench new-site "$SITE" --mariadb-root-password "$MYSQL_ROOT_PASSWORD" --admin-password "$ADMIN_PASSWORD" \
	--no-mariadb-socket --install-app builder --install-app mm_builder
bench use "$SITE"
# site novo nasce em Asia/Kolkata (padrão do Frappe)
bench --site "$SITE" execute frappe.db.set_single_value --args "[\"System Settings\", \"time_zone\", \"$FUSO_HORARIO\"]"
bench --site "$SITE" clear-cache

passo "Procfile de produção: gunicorn no lugar do servidor de desenvolvimento"
cp "$KIT/Procfile" Procfile
cp "$KIT/wsgi_statics.py" sites/wsgi_statics.py

printf 'kit %s, criado em %s: frappe %s, builder %s, site %s\n' \
	"$KIT_VERSAO" "$(date -u +%Y-%m-%dT%H:%MZ)" "$FRAPPE_TAG" "$BUILDER_TAG" "$SITE" > "$MARCA"
passo "pronto: $(cat "$MARCA")"
