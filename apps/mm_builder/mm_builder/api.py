"""API do teste A/B: evento da página (público) e leitura para o painel."""

import time

import frappe

from mm_builder import ab, nucleo

TIPOS_DO_NAVEGADOR = frozenset({"visita", "checkout", "cta"})
LIMITE_POR_MINUTO = 60
TETO_DIARIO_POR_TESTE = 200_000
# Um visitante real gera poucos eventos por teste (visita, conversão e um token por recarga com
# clique no checkout); 500 cobre muita gente atrás do mesmo IP.
TETO_DIARIO_POR_IP = 500


def _conta(chave: str, ttl: int) -> int:
	n = frappe.cache.incrby(chave, 1)
	if n == 1:
		frappe.cache.expire(chave, ttl)
	return n


def _cabe(teste: str) -> bool:
	"""Até 60 eventos por minuto e 500 por dia por IP real, e um teto diário por teste.
	Falha fechado: sem o contador, o evento é descartado."""
	req = frappe.request
	ip = nucleo.semente(req.headers, req.remote_addr).split("|", 1)[0] or "sem-ip"
	agora = int(time.time())
	try:
		if _conta(f"mm_ab:limite:{ip}:{agora // 60}", 120) > LIMITE_POR_MINUTO:
			return False
		if _conta(f"mm_ab:ipdia:{ip}:{agora // 86400}", 2 * 86400) > TETO_DIARIO_POR_IP:
			return False
		return _conta(f"mm_ab:teto:{teste}:{agora // 86400}", 2 * 86400) <= TETO_DIARIO_POR_TESTE
	except Exception:
		return False


@frappe.whitelist(allow_guest=True, methods=["POST"])
def evento(
	teste: str,
	variante: str,
	visitante: str,
	tipo: str,
	k: str | None = None,
	token: str | None = None,
	utm_source: str | None = None,
	utm_medium: str | None = None,
	utm_campaign: str | None = None,
	utm_content: str | None = None,
	utm_term: str | None = None,
) -> dict:
	if not nucleo.VISITANTE_RE.match(visitante or "") or nucleo.eh_robo(frappe.request.headers.get("User-Agent")):
		return {"ok": 0}
	if tipo == "venda":
		# página de obrigado: a assinatura prova que o servidor entregou a página de obrigado deste
		# teste; a variante vem da primeira visita do visitante, não do navegador
		if not nucleo.TESTE_RE.match(teste or "") or not ab.assinatura_valida(teste, "obrigado", k):
			return {"ok": 0}
		if frappe.db.get_value(ab.TESTE, teste, "status") not in ("Rodando", "Pausado") or not _cabe(teste):
			return {"ok": 0}
		return {"ok": 1, "novo": int(ab.venda_da_pagina_de_obrigado(teste, visitante))}
	if tipo not in TIPOS_DO_NAVEGADOR:
		return {"ok": 0}
	t = ab.teste_rodando(teste)
	if not t or variante not in {v["chave"] for v in t["variantes"]}:
		return {"ok": 0}
	# só conta quem recebeu do servidor uma página desta variante
	if not ab.assinatura_valida(teste, variante, k) or not _cabe(teste):
		return {"ok": 0}
	if not (token and nucleo.TOKEN_RE.match(token)):
		token = None
	valores = (utm_source, utm_medium, utm_campaign, utm_content, utm_term)
	utm = {campo: v[:140] for campo, v in zip(ab.UTM, valores) if v}
	novo = ab.registrar(teste, variante, visitante, tipo, token, utm)
	return {"ok": 1, "novo": int(novo)}


@frappe.whitelist()
def listar() -> list:
	frappe.has_permission(ab.TESTE, "read", throw=True)
	testes = frappe.get_all(
		ab.TESTE,
		fields=["name", "titulo", "status", "rota_entrada", "pagina_entrada", "iniciado_em", "encerrado_em", "vencedora"],
		order_by="creation desc",
		limit=200,
	)
	nomes = [t.name for t in testes]
	visitas = {}
	if nomes:
		for teste, n in frappe.db.sql(
			"select teste, count(*) from `tabMM Teste AB Evento` where tipo='visita' and teste in %s group by teste",
			[tuple(nomes)],
		):
			visitas[teste] = n
	for t in testes:
		t["visitantes"] = visitas.get(t.name, 0)
	return testes


@frappe.whitelist()
def paginas_em_teste() -> dict:
	"""{página: [[teste, papel, status]]} dos testes não encerrados, para a visão Rotas."""
	frappe.has_permission(ab.TESTE, "read", throw=True)
	saida = {}
	for teste, status, entrada, obrigado in frappe.db.sql(
		"select name, status, pagina_entrada, pagina_obrigado from `tabMM Teste AB` where status != 'Encerrado'"
	):
		if obrigado:
			saida.setdefault(obrigado, []).append([teste, "obrigado", status])
	for teste, status, pagina, chave in frappe.db.sql(
		"""select t.name, t.status, v.pagina, v.chave from `tabMM Teste AB Variante` v
		join `tabMM Teste AB` t on t.name = v.parent where t.status != 'Encerrado'"""
	):
		saida.setdefault(pagina, []).append([teste, chave, status])
	return saida


@frappe.whitelist()
def resultado(teste: str) -> dict:
	doc = frappe.get_doc(ab.TESTE, teste)
	doc.check_permission("read")
	return ab.resultado(doc)
