# Funções comuns de instalar.sh e desinstalar.sh. Requer CONTAINER, BENCH, SITE, URL e ORIGEM.
#
# Opcionais:
#   ROTA_REF             página publicada fora de teste; a sonda exige 200 servida por ela mesma (X-Page-Name)
#   MM_AB_URL_PUBLICA    caminho público (ex. https://paginas.suaempresa.com.br): a referência é pedida
#                        também por ele, com ?mm_sonda=<nonce>, que o nginx não guarda e manda à origem
#   MM_AB_LOG_PUBLICO    access log do nginx desse caminho: a linha do nonce tem de mostrar 200 vindo da
#                        origem (args=outros, ut= numérico). MM_AB_LOG_SUDO=1 lê com sudo -n.
#   MM_AB_FIM_JANELA     epoch do fim da janela (padrão: início + 1200 s)
#
# Regras: toda leitura de estado precisa dar certo; leitura que falha interrompe a operação e
# nunca vira "ausente" nem "limpo". Toda chamada externa tem prazo (timeout -k).
#
# Ensaio de falha (só na prévia): MM_AB_ENSAIO_FALHA=registro|releitura|sonda-5xx|sonda-curl|
#   sonda-publica|chamada-travada|list-apps|redis|pgrep|instalador-vivo

# Orçamento em segundos. Cada chamada com prazo pode levar o prazo + K até o KILL; os pior-casos
# (P_*) contam isso, cada repetição de laço e o estouro da última chamada.
K=2                  # graça do timeout até o KILL
T_DOCKER=15          # chamada comum ao container
T_ESTADO=12          # leitura de estado (estado.py)
T_PGREP=3            # checagem de processos
T_INSTALL=60         # install-app dentro do container (+10 s até o KILL lá dentro)
T_ESPERA=12          # espera pelo fim de um comando no container
T_HUP=20             # espera pela troca dos workers
T_SONDA=20           # pedidos diretos da sonda (conferido antes de cada pedido de até 5 s)
C_DX=$((T_DOCKER + K))                                  # 17: uma chamada dx
C_DR=$((T_PGREP + K))                                   # 5: uma chamada dr
C_ESTADO=$((T_ESTADO + K))                              # 14: uma leitura de estado
C_INSTALL=$((T_INSTALL + 15 + K))                       # 77: install-app (prazo de fora do container)
P_ESPERA=$((T_ESPERA + C_DR + 2))                       # 19: laço + última checagem + pausa
P_HUP=$((4 * C_DR + T_HUP + 1 + C_DR))                  # 46: 4 chamadas antes, espera, última volta
P_SONDA=$((T_SONDA + 5 + 5 + 8 + 1 + 5 + 1))            # 45: direta + último pedido + referência + público + pausa + log (+KILL)
P_RELE=$((2 * C_DX))                                    # 34: recarregar ou, na falha, clear-cache
P_RETIRA=$((2 * (C_DR + P_ESPERA + C_DX + P_ESPERA + C_ESTADO))) # 148: 2 tentativas (checagem, espera, retirada, espera, leitura)
# instalar depois do corte | desfazer automático | desligar manual | volta do nginx
R_INSTALL=$((C_DR + C_INSTALL + P_ESPERA + C_ESTADO + C_DX + P_SONDA))
R_DESFAZ=$((P_ESPERA + P_RETIRA + P_RELE + P_HUP + 2 * C_ESTADO + P_SONDA))
R_DESLIGAR=$((C_DX + C_DR + C_ESTADO + P_RETIRA + P_RELE + P_HUP + 2 * C_ESTADO + P_SONDA + 2 * C_DX)) # pausar_todos + ... + marca (2 chamadas)
R_NGINX=15           # volta do conf guardado: cp + nginx -t + reload
R_MARGEM=60          # margem para o operador acionar o rollback
RESERVA=$((R_INSTALL + R_DESFAZ + R_DESLIGAR + R_NGINX + R_MARGEM))
CORTE_POS_INSTALL=$((R_DESLIGAR + R_NGINX + R_MARGEM)) # depois do install, fumaça/plugin/prova acabam antes disto

INICIO=${INICIO:-$(date +%s)}
FIM_JANELA=${MM_AB_FIM_JANELA:-$((INICIO + 1200))}

diz() { printf '%s %s\n' "$(TZ=America/Sao_Paulo date +%H:%M:%S)" "$*" >&2; }
dx() { timeout -k "$K" "${DX_T:-$T_DOCKER}" docker exec -u frappe "$CONTAINER" "$@"; }
dr() { timeout -k "$K" "$T_PGREP" docker exec "$CONTAINER" "$@"; } # como root, para processos
bench_site() { # o comando também tem prazo dentro do container (acaba antes do dx), para não ficar órfão lá
	local t=${DX_T:-$T_DOCKER}
	dx bash -lc "cd '$BENCH/sites' && timeout -k 1 $((t - 3)) '$BENCH/env/bin/python' -m frappe.utils.bench_helper frappe --site '$SITE' $*"
}
restante() { echo $((FIM_JANELA - $(date +%s))); }

ensaio() { # $1 ponto: devolve 0 (simular falha) uma única vez. MM_AB_ENSAIO_FALHA aceita lista com vírgulas.
	case ",${MM_AB_ENSAIO_FALHA:-}," in
	*",$1,"*)
		diz "ENSAIO: simulando falha em $1"
		MM_AB_ENSAIO_FALHA=$(printf '%s' ",$MM_AB_ENSAIO_FALHA," | sed "s/,$1,/,/; s/^,//; s/,$//")
		return 0
		;;
	esac
	return 1
}

trava() { # instalar e desinstalar nunca rodam ao mesmo tempo
	exec 8>/tmp/mm_builder_deploy.lock
	flock -n 8 || { diz "ERRO: outro instalar/desinstalar está rodando; espere ele encerrar"; exit 1; }
}

instalador_no_container() { # imprime vivo ou nenhum; código 1 se a checagem falhar
	# O status do pgrep é impresso lá dentro: o docker exec devolve 1 também quando o container
	# não existe, o mesmo código do "nenhum processo" do pgrep. Sem a linha "pgrep=", é falha.
	local saida status
	if ensaio pgrep; then return 1; fi
	saida=$(dr sh -c "pgrep -f 'bench_helper frappe .*(install-app|uninstall-app|remove-from-installed-apps) mm_builder' >/dev/null; echo pgrep=\$?" 2>/dev/null) || true
	status=$(printf '%s\n' "$saida" | sed -n 's/^pgrep=\([0-9]*\)$/\1/p' | tail -1)
	case "$status" in
	0) echo vivo ;;
	1) echo nenhum ;;
	*) return 1 ;;
	esac
}

sem_instalador_no_container() { # 0 só com checagem boa e nenhum instalador do mm_builder vivo
	local r
	r=$(instalador_no_container) || { diz "ERRO: não consegui checar os processos do container"; return 1; }
	[ "$r" = nenhum ] && return 0
	diz "ERRO: há um install-app/uninstall-app/remove-from-installed-apps do mm_builder rodando no container"
	return 1
}

espera_sem_instalador() { # $1 segundos. 0 quando nenhum instalador vivo; 1 se o prazo acabar ou a checagem falhar
	local limite=$(($(date +%s) + $1)) r
	while :; do
		r=$(instalador_no_container) || { diz "ERRO: não consegui checar os processos do container"; return 1; }
		if ensaio instalador-vivo; then r=vivo; MM_AB_ENSAIO_FALHA=instalador-vivo; fi
		[ "$r" = nenhum ] && return 0
		[ "$(date +%s)" -lt "$limite" ] || { diz "ERRO: instalador ainda vivo depois de $1 s"; return 1; }
		sleep 2
	done
}

estado_json() { # uma linha JSON de deploy/estado.py; código 1 se a leitura falhar
	local saida flag=""
	ensaio list-apps && return 1
	case ",${MM_AB_ENSAIO_FALHA:-}," in *",redis,"*) flag=falhar-redis ;; esac
	saida=$(timeout -k "$K" "$T_ESTADO" docker exec -i -u frappe "$CONTAINER" bash -lc "cd '$BENCH/sites' && '$BENCH/env/bin/python' - '$SITE' $flag" \
		< "$ORIGEM/deploy/estado.py" 2>/dev/null) || return 1
	saida=$(printf '%s\n' "$saida" | tail -1)
	python3 -I -c 'import json,sys; d=json.loads(sys.argv[1]); assert d["base_ok"] is True and isinstance(d["instalado"], bool) and d["cache_hooks"] in ("ausente","com_app","sem_app")' "$saida" 2>/dev/null || return 1
	printf '%s\n' "$saida"
}

campo() { python3 -I -c 'import json,sys; v=json.loads(sys.argv[1])[sys.argv[2]]; print(("sim" if v else "nao") if isinstance(v, bool) else v)' "$1" "$2"; }

estado_app() { # imprime sim ou nao (installed_apps lido no banco); código 1 se a leitura falhar
	local j
	j=$(estado_json) || return 1
	campo "$j" instalado
}

hooks_sem_app() { # 0 só com leitura boa: app fora de installed_apps e cache de hooks sem o app
	local j
	j=$(estado_json) || { diz "ERRO: não consegui ler o estado do site"; return 1; }
	[ "$(campo "$j" instalado)" = nao ] || return 1
	[ "$(campo "$j" cache_hooks)" != com_app ] || return 1
	return 0
}

rele_hooks() { # usa a função do app enquanto o pacote existe; sem ele, limpa o cache todo
	if ensaio chamada-travada; then
		dx sleep 600 >/dev/null 2>&1 # o timeout do dx corta
		return 1
	fi
	bench_site execute mm_builder.ab.recarregar_hooks >/dev/null 2>&1 || bench_site clear-cache >/dev/null 2>&1
}

hup() {
	# O mestre é o Python do gunicorn. Em produção o honcho o lança por "/bin/sh -c": um HUP
	# nesse shell o encerraria e o honcho derrubaria todos os processos do Builder.
	# Só volta 0 quando todos os workers foram trocados.
	local pid args antes depois n comuns limite
	pid=$(dr pgrep -o -f '/python[0-9.]* .*bin/gunicorn -b') || { diz "ERRO: mestre do gunicorn não achado"; return 1; }
	args=$(dr ps -o args= -p "$pid") || return 1
	case "$args" in
	*/python*gunicorn*) ;;
	*) diz "ERRO: $pid não é o mestre do gunicorn ($args)"; return 1 ;;
	esac
	antes=$(dr pgrep -P "$pid" | sort) || { diz "ERRO: não consegui listar os workers"; return 1; }
	n=$(printf '%s\n' "$antes" | sed '/^$/d' | wc -l)
	[ "$n" -ge 1 ] || { diz "ERRO: $pid não tem workers"; return 1; }
	dr kill -HUP "$pid" || return 1
	if [ "${MM_AB_ENSAIO_LENTO:-}" = 1 ]; then sleep $((T_HUP - 2)); fi # ensaio: HUP lento
	limite=$(($(date +%s) + T_HUP))
	while [ "$(date +%s)" -lt "$limite" ]; do
		sleep 1
		depois=$(dr pgrep -P "$pid" | sort || true)
		comuns=$(comm -12 <(printf '%s\n' "$antes") <(printf '%s\n' "$depois") | sed '/^$/d' | wc -l)
		if [ "$comuns" -eq 0 ] && [ "$(printf '%s\n' "$depois" | sed '/^$/d' | wc -l)" -eq "$n" ]; then
			diz "HUP no mestre $pid: os $n workers foram trocados ($(echo $depois))"
			return 0
		fi
	done
	diz "ERRO: os workers não foram trocados em $T_HUP s (antes: $(echo $antes); depois: $(echo $depois))"
	return 1
}

confere_publico() { # a referência pelo caminho público, forçada à origem e conferida no log do nginx
	local nonce codigo linha
	nonce="$(date +%s)$$$RANDOM"
	codigo=$(curl -s -o /dev/null -m 8 -w '%{http_code} %header{x-page-name}' -A "mm-builder-sonda/$nonce" \
		"$MM_AB_URL_PUBLICA/$ROTA_REF?mm_sonda=$nonce") || codigo="erro-do-curl"
	ensaio sonda-publica && codigo=503
	if [ "$codigo" != "200 $ROTA_REF" ]; then
		diz "ERRO: pelo caminho público, /$ROTA_REF respondeu '$codigo' (esperado '200 $ROTA_REF')"
		return 1
	fi
	if [ -n "${MM_AB_LOG_PUBLICO:-}" ]; then
		sleep 1
		if [ "${MM_AB_LOG_SUDO:-}" = 1 ]; then
			linha=$(timeout -k 1 5 sudo -n tail -n 5000 "$MM_AB_LOG_PUBLICO" | grep -F "mm-builder-sonda/$nonce" | tail -1) || true
		else
			linha=$(timeout -k 1 5 tail -n 5000 "$MM_AB_LOG_PUBLICO" | grep -F "mm-builder-sonda/$nonce" | tail -1) || true
		fi
		if ! printf '%s' "$linha" | grep -q -E 'args=outros 200 .* ut=[0-9]'; then
			diz "ERRO: o log do nginx não mostra o pedido $nonce respondido pela origem (linha: ${linha:-nenhuma})"
			return 1
		fi
	fi
	return 0
}

sonda_paginas() {
	# O hook do app roda em todo pedido de página. Pedidos direto no gunicorn (página inicial, rota
	# inexistente e a referência), com teto total de T_SONDA s; para no primeiro 5xx, erro ou estouro.
	local i caminho codigo alvo limite
	limite=$(($(date +%s) + T_SONDA))
	if [ "${MM_AB_ENSAIO_LENTO:-}" = 1 ]; then sleep $((T_SONDA - 4)); fi # ensaio: sonda lenta
	for i in $(seq 1 8); do
		for caminho in / /mm-ab-sonda-inexistente; do
			[ "$(date +%s)" -lt "$limite" ] || { diz "ERRO: a sonda passou de $T_SONDA s"; return 1; }
			alvo=$URL
			ensaio sonda-curl && alvo=http://127.0.0.1:1
			codigo=$(curl -s -o /dev/null -m 5 -w '%{http_code}' -H "Host: $SITE" -A 'mm-builder-sonda' "$alvo$caminho") || codigo="erro-do-curl"
			ensaio sonda-5xx && codigo=500
			case "$codigo" in
			[234][0-9][0-9]) ;;
			*)
				diz "ERRO: pedido $i de $caminho respondeu $codigo"
				return 1
				;;
			esac
		done
		if [ -n "${ROTA_REF:-}" ]; then
			[ "$(date +%s)" -lt "$limite" ] || { diz "ERRO: a sonda passou de $T_SONDA s"; return 1; }
			codigo=$(curl -s -o /dev/null -m 5 -w '%{http_code} %header{x-page-name}' -H "Host: $SITE" -A 'mm-builder-sonda' "$URL/$ROTA_REF") || codigo="erro-do-curl"
			if [ "$codigo" != "200 $ROTA_REF" ]; then
				diz "ERRO: a página de referência /$ROTA_REF respondeu '$codigo' (esperado '200 $ROTA_REF')"
				return 1
			fi
		fi
		[ "$(date +%s)" -lt "$limite" ] || { diz "ERRO: a sonda passou de $T_SONDA s"; return 1; }
	done
	if [ -n "${ROTA_REF:-}" ] && [ -n "${MM_AB_URL_PUBLICA:-}" ]; then
		confere_publico || return 1
	fi
	diz "sonda: 16 pedidos de página sem 5xx${ROTA_REF:+, a referência /$ROTA_REF 8 vezes 200}${MM_AB_URL_PUBLICA:+ e pelo caminho público, vinda da origem}"
}

retira_do_registro() {
	# Tira mm_builder de installed_apps. Se o comando falhar ou estourar o prazo (pode já ter
	# gravado no banco), espera ele acabar no container, relê o estado e tenta uma vez mais.
	# 0 = confirmado fora; 1 = inconclusivo (comando vivo ou leitura falhou).
	local tentativa e
	for tentativa in 1 2; do
		sem_instalador_no_container || { espera_sem_instalador "$T_ESPERA" || return 1; }
		if ensaio retirada-inconclusiva; then
			diz "ENSAIO: retirada inconclusiva"
			return 1
		fi
		if ensaio retirada-parcial; then
			bench_site remove-from-installed-apps mm_builder >/dev/null 2>&1 || true
			diz "ENSAIO: o comando gravou e a resposta se perdeu"
		else
			bench_site remove-from-installed-apps mm_builder >/dev/null 2>&1 || diz "aviso: remove-from-installed-apps não confirmou (tentativa $tentativa)"
		fi
		espera_sem_instalador "$T_ESPERA" || return 1
		e=$(estado_app) || { diz "ERRO: não consegui ler installed_apps"; return 1; }
		[ "$e" = nao ] && return 0
	done
	diz "ERRO: mm_builder segue em installed_apps depois de 2 tentativas"
	return 1
}
