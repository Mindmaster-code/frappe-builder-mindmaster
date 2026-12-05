"""Pontos de entrada dos hooks do teste A/B.

Ficam mínimos de propósito: qualquer erro no teste A/B cai aqui, é registrado e
a página segue pelo caminho padrão do Builder. O site não pode cair por causa do A/B.
"""

import frappe

_EU = "mm_builder.resolver.resolve"


def resolve(path):
	destino = None
	try:
		from mm_builder import ab

		destino = ab.escolher(path)
	except Exception:
		frappe.local.mm_ab = None
		_nao_guardar(path)
		_registra("resolve")
	return destino or _padrao(path)


def _nao_guardar(path):
	"""Na falha, a página padrão de uma rota em teste não pode ir para o micro-cache do nginx:
	ela ficaria presa lá depois que o teste voltasse. As outras rotas seguem guardáveis."""
	try:
		from mm_builder import ab

		if not ab.rota_talvez_em_teste(path):
			return
	except Exception:
		pass
	try:
		frappe.local.response_headers["X-From-Cache"] = "False"
	except Exception:
		pass


def _padrao(path):
	"""O que o Frappe usaria sem este app: o resolver anterior na lista de hooks."""
	anteriores = [h for h in frappe.get_hooks("website_path_resolver") if h != _EU]
	if anteriores:
		return frappe.get_attr(anteriores[-1])(path)
	from frappe.website.path_resolver import resolve_path

	return resolve_path(path)


def after_request(response=None, request=None):
	try:
		from mm_builder import ab

		ab.depois(response, request)
	except Exception:
		_registra("after_request")


def pagina_mudou(doc, method=None):
	try:
		from mm_builder import ab

		ab.pagina_mudou(doc, method)
	except Exception:
		_registra("pagina_mudou")


def _registra(onde: str):
	try:
		frappe.logger("mm_builder").exception(f"mm_builder.{onde} falhou")
	except Exception:
		pass
