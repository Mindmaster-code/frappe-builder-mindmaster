"""Estado do mm_builder num site, lido na fonte, sem depender do código do app.

Roda dentro do container, em sites/, pelo stdin: python - <site>
Imprime uma linha JSON:
  instalado    mm_builder em installed_apps, lido direto de tabDefaultValue (sem cache)
  base_ok      frappe e builder na mesma lista (leitura válida)
  cache_hooks  "ausente", "com_app" ou "sem_app": o que os processos web leem em client_cache['app_hooks']

O list-apps lê o DocType Installed Applications, gravado depois de installed_apps no
install-app; numa falha entre os dois, ele diria "ausente" com o app registrado. Daí esta leitura.
"""

import json
import pickle
import sys

import frappe
import redis

site = sys.argv[1]
ensaio_redis = len(sys.argv) > 2 and sys.argv[2] == "falhar-redis"
frappe.init(site=site, sites_path=".")
frappe.connect()
try:
	linhas = frappe.db.sql(
		"select defvalue from `tabDefaultValue` where parent = '__global' and defkey = 'installed_apps'"
	)
	apps = json.loads(linhas[0][0]) if linhas and linhas[0][0] else None
	if not isinstance(apps, list) or not all(isinstance(a, str) for a in apps):
		raise SystemExit("installed_apps ilegível")
	# Leitura crua do Redis: erro de conexão levanta exceção (o client_cache do Frappe
	# devolveria None, igual a chave inexistente). Chave = make_key("app_hooks").
	if ensaio_redis:
		raise redis.exceptions.ConnectionError("ensaio: falha simulada de leitura do Redis")
	chave = f"{frappe.local.conf.get('db_name')}|app_hooks".encode()
	bruto = redis.Redis.get(frappe.cache, chave)
	if bruto is None:
		cache_hooks = "ausente"
	else:
		try:
			valor = pickle.loads(bruto)
		except Exception:
			raise SystemExit("cache de hooks ilegível")
		cache_hooks = "com_app" if "mm_builder" in json.dumps(valor, default=str) else "sem_app"
	print(
		json.dumps(
			{
				"instalado": "mm_builder" in apps,
				"base_ok": "frappe" in apps and "builder" in apps,
				"cache_hooks": cache_hooks,
			}
		)
	)
finally:
	frappe.destroy()
