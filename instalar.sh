#!/usr/bin/env bash
# Instala o Frappe Builder do kit nesta máquina: banco, Redis, bench nas versões fixas, site e apps.
#
#   cp env.exemplo .env   # e preencha
#   ./instalar.sh         # primeira vez: 20 a 40 min. Depois: confere, sobe o que estiver parado e sai.
#
# Não mexe no nginx nem no systemd do host: gera nginx/frappe-builder.conf e mostra os comandos.
set -euo pipefail
cd "$(dirname "$0")"
KIT_DIR=$(pwd)
ROTULO=frappe-builder-servidor

diz() { printf '%s %s\n' "$(date +%H:%M:%S)" "$*"; }
erro() {
	diz "ERRO: $*" >&2
	exit 1
}
le_env() { # valor de $1 no .env, sem aspas em volta; nunca executa o arquivo
	local v
	v=$(sed -n "s/^$1=//p" .env | tail -1)
	v=${v%\"}
	v=${v#\"}
	v=${v%\'}
	v=${v#\'}
	printf '%s' "$v"
}

[ -f .env ] || erro "falta o .env: cp env.exemplo .env e preencha"
chmod 600 .env
for v in COMPOSE_PROJECT_NAME SITE MYSQL_ROOT_PASSWORD PORTA_WEB PORTA_SOCKETIO PORTA_NGINX; do
	[ -n "$(le_env "$v")" ] || erro "preencha $v no .env"
done
PROJETO=$(le_env COMPOSE_PROJECT_NAME)
SITE=$(le_env SITE)
PORTA_WEB=$(le_env PORTA_WEB)
PORTA_SOCKETIO=$(le_env PORTA_SOCKETIO)
PORTA_NGINX=$(le_env PORTA_NGINX)
FUSO_HORARIO=$(le_env FUSO_HORARIO)
FUSO_HORARIO=${FUSO_HORARIO:-America/Sao_Paulo}
[[ $SITE =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ ]] || erro "SITE inválido: use só o domínio, em minúsculas (ex.: paginas.suaempresa.com.br)"
[[ $FUSO_HORARIO =~ ^[A-Za-z]+(/[A-Za-z0-9_+-]+){0,2}$ ]] || erro "FUSO_HORARIO inválido: use o nome IANA (ex.: America/Sao_Paulo)"
[[ $PROJETO =~ ^[a-z0-9][a-z0-9_-]*$ ]] || erro "COMPOSE_PROJECT_NAME inválido: minúsculas, números, - e _"
for p in "$PORTA_WEB" "$PORTA_SOCKETIO" "$PORTA_NGINX"; do [[ $p =~ ^[0-9]+$ ]] || erro "porta inválida: $p"; done
docker compose version > /dev/null 2>&1 || erro "precisa do Docker com o plugin compose"
command -v curl > /dev/null || erro "precisa do curl"

# Guarda: nunca reaproveita contêiner ou volume de outro projeto com o mesmo nome.
for vol in "${PROJETO}_frappe-bench-data" "${PROJETO}_mariadb-data"; do
	if docker volume inspect "$vol" > /dev/null 2>&1; then
		[ "$(docker volume inspect "$vol" --format '{{index .Labels "com.mindmaster.kit"}}')" = "$ROTULO" ] ||
			erro "o volume $vol existe e não foi criado por este kit. Use outro COMPOSE_PROJECT_NAME no .env"
	fi
done
for c in $(docker ps -aq --filter "label=com.docker.compose.project=$PROJETO"); do
	[ "$(docker inspect "$c" --format '{{index .Config.Labels "com.mindmaster.kit"}}')" = "$ROTULO" ] ||
		erro "o projeto $PROJETO já tem contêiner que não é deste kit. Use outro COMPOSE_PROJECT_NAME no .env"
done

if ! docker volume inspect "${PROJETO}_frappe-bench-data" > /dev/null 2>&1; then
	raiz=$(docker info -f '{{.DockerRootDir}}')
	livre=$(df -Pk "$raiz" | awk 'NR==2 {print int($4 / 1048576)}')
	[ "$livre" -ge 12 ] || erro "a primeira instalação precisa de 12 GB livres em $raiz; há $livre GB"
fi

diz "subindo MariaDB e Redis (projeto $PROJETO)"
docker compose up -d mariadb redis
for _ in $(seq 90); do
	[ "$(docker inspect "$(docker compose ps -q mariadb)" --format '{{.State.Health.Status}}')" = healthy ] && break
	sleep 2
done
[ "$(docker inspect "$(docker compose ps -q mariadb)" --format '{{.State.Health.Status}}')" = healthy ] ||
	erro "o MariaDB não ficou saudável (docker compose logs mariadb)"

if docker compose run --rm -T --no-deps frappe test -f /home/frappe/frappe-bench/.kit; then
	diz "bench já criado; nada a montar"
else
	ADMIN_PASSWORD=$(le_env ADMIN_PASSWORD)
	[ -n "$ADMIN_PASSWORD" ] || erro "preencha ADMIN_PASSWORD no .env para a primeira instalação"
	MYSQL_ROOT_PASSWORD=$(le_env MYSQL_ROOT_PASSWORD)
	export SITE ADMIN_PASSWORD MYSQL_ROOT_PASSWORD FUSO_HORARIO # só para o docker compose run abaixo; não entram no ps
	diz "montando o bench: 20 a 40 min na primeira vez"
	docker compose run --rm -T --no-deps -e SITE -e ADMIN_PASSWORD -e MYSQL_ROOT_PASSWORD -e FUSO_HORARIO \
		frappe bash /workspace/criar-bench.sh
	unset ADMIN_PASSWORD MYSQL_ROOT_PASSWORD
fi

diz "subindo o Frappe"
docker compose up -d frappe
codigo=000
for _ in $(seq 120); do
	codigo=$(curl -s -o /dev/null -w '%{http_code}' -H "Host: $SITE" "http://127.0.0.1:$PORTA_WEB/api/method/ping" || true)
	[ "$codigo" = 200 ] && break
	sleep 2
done
[ "$codigo" = 200 ] || erro "o Frappe não respondeu em http://127.0.0.1:$PORTA_WEB (docker compose logs frappe)"
diz "Frappe respondendo em http://127.0.0.1:$PORTA_WEB"

sed -e "s/{{PORTA_WEB}}/$PORTA_WEB/g" -e "s/{{PORTA_SOCKETIO}}/$PORTA_SOCKETIO/g" -e "s/{{PORTA_NGINX}}/$PORTA_NGINX/g" \
	nginx/frappe-builder.conf.modelo > nginx/frappe-builder.conf

cat << FIM

Pronto. Falta o que mexe no host (precisa de sudo):

1. nginx com micro-cache na frente do Frappe (escuta 127.0.0.1:$PORTA_NGINX):
   sudo cp "$KIT_DIR/nginx/frappe-builder.conf" /etc/nginx/conf.d/frappe-builder.conf
   sudo nginx -t && sudo systemctl reload nginx

2. Limpeza do micro-cache quando alguém publica ou inicia um teste A/B:
   sudo install -m 755 "$KIT_DIR/nginx/frappe-builder-cache-purga.py" /usr/local/sbin/
   sudo install -m 644 "$KIT_DIR/nginx/frappe-builder-cache-purga.service" /etc/systemd/system/
   sudo systemctl daemon-reload && sudo systemctl enable --now frappe-builder-cache-purga

3. HTTPS: aponte $SITE para 127.0.0.1:$PORTA_NGINX (Cloudflare Tunnel, Caddy ou certbot no nginx).

4. Abra https://$SITE/builder, entre como Administrator e aceite o plugin "Testes A/B e Rotas"
   quando o painel pedir.
FIM
