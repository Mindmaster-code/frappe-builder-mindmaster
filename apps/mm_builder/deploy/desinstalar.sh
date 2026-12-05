#!/usr/bin/env bash
# Tira o app mm_builder de um site, por etapas. Serve também para limpar uma instalação interrompida.
#
#   deploy/desinstalar.sh <container> <bench> <site> <url-gunicorn> desligar       [rota-ref]  # hooks param; código, tabelas e dados ficam
#   deploy/desinstalar.sh <container> <bench> <site> <url-gunicorn> apagar         [rota-ref]  # uninstall-app (apaga tabelas, com backup); o código fica
#   deploy/desinstalar.sh <container> <bench> <site> <url-gunicorn> remover-codigo [rota-ref]  # 1 h depois de desligar/apagar e com worker/agendador reiniciados; tabelas ficam
#
# Rollback de produção: pausar os testes (mm_builder.ab.pausar_todos) → desligar. O pacote fica
# no disco: job em fila, agendador ou processo com cache antigo que ainda chamar o app acha o
# código. remover-codigo só 1 h depois (MM_AB_FORCAR_REMOCAO=1 pula a espera, para ensaio).
#
# Regras (julgamentos de 04/dez): toda leitura de estado precisa dar certo, senão nada muda.
# Sucesso só depois de reler banco e Redis DEPOIS do HUP e de as páginas responderem pela origem
# e, com MM_AB_URL_PUBLICA, pelo caminho público. Nada mexe no registro com instalador vivo.
set -euo pipefail

CONTAINER=${1:?container}
BENCH=${2:?caminho do bench no container}
SITE=${3:?site}
URL=${4:?url do gunicorn, ex. http://127.0.0.1:8010}
MODO=${5:?desligar, apagar ou remover-codigo}
ROTA_REF=${6:-} # página publicada fora de teste; a sonda exige 200 servido por ela mesma

ORIGEM=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=comum.sh
. "$ORIGEM/deploy/comum.sh"
trava

APP=$BENCH/apps/mm_builder
MARCA_DESLIGADO="$APP/.desligado_em"
ESPERA_REMOCAO_S=3600

ler_estado() {
	local e
	e=$(estado_app) || { diz "ERRO: não consegui ler installed_apps; nada mudou"; exit 1; }
	echo "$e"
}

confere_desligado() {
	local e
	e=$(ler_estado)
	[ "$e" = nao ] || { diz "ERRO: mm_builder ainda em installed_apps"; exit 1; }
	hooks_sem_app || { diz "ERRO: hooks citam mm_builder (ou não foram lidos)"; exit 1; }
}

fecha_desligamento() { # depois do registro sair: relê hooks, HUP, relê banco e Redis, sonda, marca a hora
	rele_hooks || true
	hup || { diz "ERRO: workers não trocados"; exit 1; }
	confere_desligado
	sonda_paginas || { diz "ERRO: páginas com falha depois de desligar"; exit 1; }
	if dx test -d "$APP"; then dx bash -c "date +%s > '$MARCA_DESLIGADO'"; fi
}

fundo_reiniciado_desde() { # $1 epoch. 0 se todo worker/agendador do Frappe começou depois de $1 (ou não há nenhum)
	# Job em fila e processo de fundo com hooks antigos podem chamar o app: o código só sai
	# depois que esses processos foram reiniciados (restart do container, que reinicia o honcho).
	local saida status pid etimes agora
	saida=$(dr sh -c "pgrep -f 'bench_helper frappe (worker|schedule)'; echo pgrep=\$?" 2>/dev/null) || return 1
	status=$(printf '%s\n' "$saida" | sed -n 's/^pgrep=\([0-9]*\)$/\1/p' | tail -1)
	case "$status" in
	1) return 0 ;;
	0) ;;
	*) return 1 ;;
	esac
	agora=$(date +%s)
	for pid in $(printf '%s\n' "$saida" | grep -E '^[0-9]+$'); do
		etimes=$(dr ps -o etimes= -p "$pid" | tr -d ' ') || return 1
		[ $((agora - etimes)) -gt "$1" ] || { diz "o processo de fundo $pid começou antes do desligar"; return 1; }
	done
	return 0
}

remove_codigo() {
	local sp desde idade
	confere_desligado
	desde=$(dx cat "$MARCA_DESLIGADO" 2>/dev/null || true)
	[ -n "$desde" ] || { diz "ERRO: sem registro de quando o app foi desligado; rode desligar antes"; exit 1; }
	if [ "${MM_AB_FORCAR_REMOCAO:-}" != 1 ]; then
		idade=$(($(date +%s) - desde))
		[ "$idade" -ge "$ESPERA_REMOCAO_S" ] || { diz "ERRO: desligado há $idade s; o código só sai depois de $ESPERA_REMOCAO_S s"; exit 1; }
	fi
	fundo_reiniciado_desde "$desde" || { diz "ERRO: worker/agendador do Frappe não foram reiniciados depois do desligar (reinicie o container); o código fica"; exit 1; }
	hup || { diz "ERRO: workers não trocados; o código fica"; exit 1; }
	# de novo, depois do HUP e logo antes de apagar
	sem_instalador_no_container || { diz "nada foi removido"; exit 1; }
	confere_desligado
	sp=$(dx "$BENCH/env/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
	dx rm -f "$sp/mm_builder" "$BENCH/sites/assets/mm_builder"
	dx sed -i '/^mm_builder$/d' "$BENCH/sites/apps.txt"
	dx rm -rf "$APP" "$BENCH/apps/.mm_builder.anterior" "$BENCH/apps/.mm_builder.novo"
	hup || { diz "ERRO: workers não trocados depois da remoção"; exit 1; }
	sonda_paginas || { diz "ERRO: páginas com falha depois da remoção"; exit 1; }
}

sem_instalador_no_container || { diz "nada foi feito"; exit 1; }
ESTADO=$(ler_estado)
diz "mm_builder em installed_apps: $ESTADO"

case "$MODO" in
desligar)
	if [ "$ESTADO" = sim ]; then
		retira_do_registro || { diz "ERRO: a retirada do registro ficou inconclusiva; nada mais foi feito. Rode desligar de novo"; exit 1; }
	fi
	fecha_desligamento
	diz "mm_builder desligado em $SITE: fora de installed_apps e do cache de hooks depois do HUP, páginas respondendo; código, tabelas e dados preservados"
	;;
apagar)
	if [ "$ESTADO" = sim ]; then
		sem_instalador_no_container || { diz "nada mudou"; exit 1; }
		bench_site uninstall-app mm_builder --yes
		fecha_desligamento
		diz "mm_builder apagado de $SITE: tabelas removidas pelo uninstall-app (backup em sites/$SITE/private/backups); o código fica até remover-codigo"
	else
		diz "mm_builder já está fora de installed_apps: o uninstall-app não roda e as tabelas ficam. Para tirar o código: remover-codigo"
	fi
	;;
remover-codigo)
	remove_codigo
	diz "código do mm_builder removido de $SITE; tabelas e dados preservados"
	;;
*)
	echo "modo inválido: $MODO" >&2
	exit 2
	;;
esac
