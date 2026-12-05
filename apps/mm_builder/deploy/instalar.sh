#!/usr/bin/env bash
# Instala, atualiza ou volta o app mm_builder num bench do Frappe Builder em Docker,
# sem reiniciar o container.
#
# Uso:
#   deploy/instalar.sh <container> <bench> <site> <url-gunicorn> instalar  [rota-ref]  # primeira vez no site
#   deploy/instalar.sh <container> <bench> <site> <url-gunicorn> atualizar [rota-ref]  # código novo
#   deploy/instalar.sh <container> <bench> <site> <url-gunicorn> voltar    [rota-ref]  # volta à cópia anterior
#
# rota-ref: uma página publicada que não está em teste; a sonda exige 200 servido por ela mesma
# (X-Page-Name). Em produção, use sempre (ex.: desafio-gestao-agil/mini-curso-max).
#
# Produção: frappe-builder-frappe-1 /home/frappe/frappe-bench                    <site>                    http://127.0.0.1:8010
# Prévia:   mm-builder-preview-web  /home/frappe/.frappe-upgrade-16.61.0-20261125 builder-preview.localhost http://127.0.0.1:8916
#
# Ordem (julgamentos de 04/dez): código e symlink → HUP com todos os workers trocados → só então
# install-app → releitura dos hooks → 24 pedidos de página direto no gunicorn. Qualquer falha
# depois do install-app desfaz e confere: app fora de installed_apps, hooks lidos e sem o app,
# workers trocados, páginas respondendo. (O Frappe v16 recusa método de app não instalado antes
# de importar, então não há sonda de import útil antes do install.)
# O app entra no Python por symlink em site-packages: o mestre do gunicorn (sem preload) não
# relê .pth, mas acha um pacote novo em site-packages. A cópia anterior fica em
# apps/.mm_builder.anterior (uma só) para o modo voltar.
set -euo pipefail

CONTAINER=${1:?container}
BENCH=${2:?caminho do bench no container}
SITE=${3:?site}
URL=${4:?url do gunicorn, ex. http://127.0.0.1:8010}
MODO=${5:?instalar, atualizar ou voltar}
ROTA_REF=${6:-}

ORIGEM=$(cd "$(dirname "$0")/.." && pwd)
# shellcheck source=comum.sh
. "$ORIGEM/deploy/comum.sh"
APP=$BENCH/apps/mm_builder
NOVO=$BENCH/apps/.mm_builder.novo
ANTERIOR=$BENCH/apps/.mm_builder.anterior
DOCTYPES=(mm_teste_ab_variante mm_teste_ab_evento mm_teste_ab)
MARCA=".mm_versao"
VERSAO="$(date -u +%Y%m%dT%H%M%S)-$$-$RANDOM"
trava

importa() {
	dx bash -lc "cd '$BENCH/sites' && '$BENCH/env/bin/python' -c 'import mm_builder.hooks, mm_builder.resolver, mm_builder.ab, mm_builder.api; print(mm_builder.__file__)'"
}

troca() { # $1 de. Falha em qualquer passo; depois confere que APP é a versão nova.
	dx bash -c "set -euo pipefail; rm -rf '$ANTERIOR'; if [ -e '$APP' ]; then mv '$APP' '$ANTERIOR'; fi; mv '$1' '$APP'" \
		|| { diz "ERRO: a troca de pastas falhou"; return 1; }
	[ "$(dx cat "$APP/$MARCA" 2>/dev/null)" = "$VERSAO" ] || { diz "ERRO: $APP não tem a versão nova ($VERSAO)"; return 1; }
	dx test -f "$APP/mm_builder/__init__.py" || { diz "ERRO: $APP sem o pacote mm_builder"; return 1; }
	diz "código novo em $APP (versão $VERSAO)"
}

volta_codigo() { # decide pelo marcador de versão o que está em APP
	local marca
	if ! dx test -e "$APP"; then
		if dx test -d "$ANTERIOR" && dx mv "$ANTERIOR" "$APP"; then
			diz "APP tinha sumido no meio da troca: código anterior recolocado"
		else
			diz "ERRO: APP sumiu e não há cópia anterior para recolocar"
		fi
		return
	fi
	marca=$(dx cat "$APP/$MARCA" 2>/dev/null || true)
	if [ "$marca" != "$VERSAO" ]; then
		diz "o código em uso é o anterior; nada a recolocar"
		return
	fi
	if dx test -d "$ANTERIOR"; then
		if dx bash -c "set -euo pipefail; rm -rf '$NOVO'; mv '$APP' '$NOVO'; mv '$ANTERIOR' '$APP'"; then
			diz "código anterior recolocado"
		else
			diz "ERRO: não consegui recolocar o código anterior"
		fi
	else
		diz "primeira instalação sem cópia anterior: o código novo fica, sem app registrado"
	fi
}

liga_no_ambiente() {
	local sp
	sp=$(dx "$BENCH/env/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
	dx ln -sfn "$APP/mm_builder" "$sp/mm_builder"
	dx ln -sfn "$APP/mm_builder/public" "$BENCH/sites/assets/mm_builder"
	dx bash -c "cd '$BENCH/sites' && grep -qx mm_builder apps.txt || { [ -z \"\$(tail -c1 apps.txt)\" ] || echo >> apps.txt; echo mm_builder >> apps.txt; }"
	diz "app no ambiente: $sp/mm_builder, assets e apps.txt"
}

desfaz_install() {
	# Volta ao estado de antes do install-app e confere cada ponto. Código e tabelas ficam.
	# Nunca mexe no registro com um instalador vivo ou sem confirmar que não há nenhum.
	local falhou=0 estado
	if ! espera_sem_instalador "$T_ESPERA"; then
		diz "ERRO: não desfaço o registro sem confirmar o fim do instalador; siga o rollback manual do README"
		return 1
	fi
	diz "desfazendo o install"
	if ! retira_do_registro; then
		# sem confirmar a retirada, nada mais é tocado (nem hooks, nem HUP): o rollback é manual
		diz "ERRO: a retirada do registro ficou inconclusiva; parei aqui. Siga o rollback manual do README (desinstalar.sh desligar)"
		return 1
	fi
	rele_hooks || diz "aviso: a releitura dos hooks falhou"
	hup || falhou=1
	estado=$(estado_app) || { diz "ERRO: não consegui ler installed_apps"; estado=erro; }
	[ "$estado" = nao ] || { diz "ERRO: mm_builder ainda em installed_apps ($estado)"; falhou=1; }
	hooks_sem_app || { diz "ERRO: hooks ainda citam mm_builder (ou não foram lidos)"; falhou=1; }
	sonda_paginas || falhou=1
	if [ "$falhou" -eq 0 ]; then
		diz "install desfeito e conferido: app fora de installed_apps, hooks sem o app, workers trocados, páginas respondendo"
	else
		diz "ERRO: o desfazer não se confirmou; siga o rollback manual do README (desinstalar.sh desligar)"
	fi
	return "$falhou"
}

if [ "$MODO" = voltar ]; then
	dx test -d "$ANTERIOR" || { diz "sem cópia anterior em $ANTERIOR"; exit 1; }
	dx bash -c "set -euo pipefail; rm -rf '$NOVO'; mv '$APP' '$NOVO'; mv '$ANTERIOR' '$APP'; mv '$NOVO' '$ANTERIOR'"
	importa
	hup
	rele_hooks
	sonda_paginas
	diz "voltou à cópia anterior"
	exit 0
fi

[ "$MODO" = instalar ] || [ "$MODO" = atualizar ] || { echo "modo inválido: $MODO" >&2; exit 2; }

# Pré-condições, antes de qualquer mudança (sob a trava).
sem_instalador_no_container || exit 1
JSON=$(estado_json) || { diz "ERRO: não consegui ler o estado do site; nada foi feito"; exit 1; }
ESTADO=$(campo "$JSON" instalado)
CACHE=$(campo "$JSON" cache_hooks)
diz "mm_builder em installed_apps: $ESTADO; cache de hooks: $CACHE"
if [ "$MODO" = instalar ] && { [ "$ESTADO" != nao ] || [ "$CACHE" = com_app ]; }; then
	diz "ERRO: instalar exige o app fora de installed_apps e do cache de hooks; use atualizar. Nada foi feito"
	exit 1
fi
if [ "$MODO" = atualizar ] && [ "$ESTADO" != sim ]; then
	diz "ERRO: atualizar exige o app instalado; use instalar. Nada foi feito"
	exit 1
fi

diz "testes puros"
python3 -I -m unittest discover -s "$ORIGEM/tests" -q

diz "copiando o código para $NOVO"
dx rm -rf "$NOVO"
dx mkdir -p "$NOVO"
tar -C "$ORIGEM" --exclude=__pycache__ --exclude=./tests --exclude=./deploy -cf - . \
	| timeout -k 5 120 docker exec -i -u frappe "$CONTAINER" tar -C "$NOVO" -xf -
dx bash -c "printf '%s' '$VERSAO' > '$NOVO/$MARCA'"
troca "$NOVO" || { volta_codigo; exit 1; }
liga_no_ambiente

if ! importa; then
	diz "ERRO: o app não importa; voltando o código"
	volta_codigo
	exit 1
fi

if [ "$MODO" = instalar ]; then
	# Antes dos hooks valerem: todo worker trocado depois que o pacote apareceu em site-packages.
	hup
	# Corte de prazo: o registro só começa se a janela ainda comporta o pior caso
	# (install-app 180 s + 20 s de KILL, espera de 60 s, desfazer com HUP e sonda).
	# Reserva o pior caso do install, do desfazer automático, de um desligar manual e da volta do
	# nginx (RESERVA em comum.sh, somada por componente).
	diz "janela: restam $(restante) s; reserva $RESERVA s (install $R_INSTALL, desfazer $R_DESFAZ, desligar $R_DESLIGAR, nginx $R_NGINX, margem $R_MARGEM)"
	if [ "$(restante)" -lt "$RESERVA" ]; then
		diz "ERRO: restam $(restante) s na janela e o pior caso pede $RESERVA s; nada foi registrado"
		exit 1
	fi
	if ! sem_instalador_no_container; then
		diz "nada foi registrado; o código novo fica no disco, sem app instalado"
		exit 1
	fi
	diz "install-app no site $SITE (prazo de $T_INSTALL s dentro do container, KILL 10 s depois)"
	ok=1
	DX_T=$((T_INSTALL + 15)) dx bash -lc "cd '$BENCH/sites' && timeout -k 10 $T_INSTALL '$BENCH/env/bin/python' -m frappe.utils.bench_helper frappe --site '$SITE' install-app mm_builder" || ok=0
	# o registro só é lido ou desfeito depois de confirmar que o instalador acabou
	if ! espera_sem_instalador "$T_ESPERA"; then
		diz "ERRO: instalador vivo ou checagem sem resposta; não mexo no registro. Siga o rollback manual do README"
		exit 1
	fi
	if [ "$ok" -eq 1 ] && ensaio registro; then ok=0; fi
	if [ "$ok" -eq 1 ] && [ "$(estado_app || echo erro)" != sim ]; then
		diz "ERRO: depois do install-app, mm_builder não aparece em installed_apps"
		ok=0
	fi
	if [ "$ok" -eq 1 ]; then
		if ensaio chamada-travada; then
			dx sleep 600 >/dev/null 2>&1 || true # o timeout do dx corta em T_DOCKER s
			ok=0
		elif ensaio releitura || ! bench_site execute mm_builder.ab.recarregar_hooks; then
			ok=0
		fi
	fi
	if [ "$ok" -eq 1 ]; then sonda_paginas || ok=0; fi
	if [ "$ok" -eq 0 ]; then
		desfaz_install || true
		exit 1
	fi
else
	# Schema antes dos workers novos: a mudança de DocType tem de ser aditiva (coluna nova,
	# opção nova), para o código antigo seguir funcionando até o HUP. Remover ou renomear
	# campo exige duas atualizações: primeiro o código que não usa mais, depois o schema.
	for dt in "${DOCTYPES[@]}"; do
		DX_T=60 dx bash -lc "cd '$BENCH/sites' && timeout -k 5 45 '$BENCH/env/bin/python' -m frappe.utils.bench_helper frappe --site '$SITE' execute frappe.reload_doc --kwargs \"{'module':'mm_builder','dt':'doctype','dn':'$dt','force':True}\""
	done
	diz "doctypes recarregados"
	hup
	rele_hooks
	sonda_paginas || { diz "ERRO depois da atualização: rode o modo voltar"; exit 1; }
fi
diz "pronto: $MODO em $CONTAINER ($SITE); o rollback manual tem de começar antes de restarem $CORTE_POS_INSTALL s (restam $(restante) s)"
