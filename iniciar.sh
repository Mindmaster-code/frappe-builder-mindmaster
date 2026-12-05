#!/usr/bin/env bash
# Comando do serviço frappe: sobe o bench que o criar-bench.sh montou.
B=/home/frappe/frappe-bench
if [ ! -f "$B/.kit" ]; then
	echo "o bench ainda não foi criado: rode ./instalar.sh no host" >&2
	sleep 300 # evita reinício em laço enquanto ninguém instalou
	exit 1
fi
cd "$B" && exec bench start
