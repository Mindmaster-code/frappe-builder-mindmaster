"""Teste A/B nativo do Builder: mapa de testes, escolha da variante, injeção e eventos.

Como funciona: o resolver devolve a rota da variante para a URL em teste, e o
Builder renderiza a variante na URL original. O cache de página do Frappe usa a
rota resolvida, então cada variante tem o seu. A resposta em teste sai com
X-From-Cache: False, e o micro-cache do nginx não a guarda.
"""

import hashlib
import hmac
import json
import time
from urllib.parse import urlparse

import frappe
from frappe.utils import cint

from mm_builder import estatistica, nucleo

TESTE = "MM Teste AB"
VARIANTE = "MM Teste AB Variante"
EVENTO = "MM Teste AB Evento"
CHAVE_MAPA = "mm_ab:mapa"
TTL_MAPA = 300
ATIVOS = ("Rodando", "Encerrado")
UTM = ("utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term")
# Fichas da casa: postam por fetch e respondem JSON. Conversão contada no servidor.
FORMULARIOS = frozenset(
	{
		"/api/method/captura_campanha",
		"/api/method/inscricao_webinar",
		"/api/method/registra_interesse",
	}
)
CAMPOS_PAGINA = ["name", "route", "published", "staging", "dynamic_route", "authenticated_access"]
# Campos que mudam o que o visitante vê: mudança com o teste rodando fica registrada no teste.
CAMPOS_CONTEUDO = ("blocks", "head_html", "body_html", "client_scripts", "route", "page_title")
VALIDADE_ASSINATURA_DIAS = 7
# Eventos que carregam token de jornada de um clique no checkout. "token" não conta como conversão:
# guarda o token de cada clique depois do primeiro (o mpo-meta-track troca o token a cada carga da página).
COM_TOKEN = ("checkout", "token")
TOKENS_POR_VISITANTE = 20

# Rotas do último mapa lido por este processo e quando foi lido. Serve ao resolver quando o
# mapa falha: só essas rotas deixam de ir para o micro-cache. Lista ausente, limpa ou com mais
# de VALIDADE_ROTAS_S segundos (outro processo pode ter iniciado um teste) vale como "toda rota".
_ROTAS_CONHECIDAS = None
_ROTAS_LIDAS_EM = 0.0
VALIDADE_ROTAS_S = 60


# ---------------------------------------------------------------- mapa


def obter_mapa() -> dict:
	global _ROTAS_CONHECIDAS, _ROTAS_LIDAS_EM
	mapa = frappe.cache.get_value(CHAVE_MAPA)
	if mapa is None:
		mapa = montar_mapa()
		frappe.cache.set_value(CHAVE_MAPA, mapa, expires_in_sec=TTL_MAPA)
	_ROTAS_CONHECIDAS = frozenset(mapa)
	_ROTAS_LIDAS_EM = time.monotonic()
	return mapa


def rota_talvez_em_teste(path: str) -> bool:
	if _ROTAS_CONHECIDAS is None or time.monotonic() - _ROTAS_LIDAS_EM > VALIDADE_ROTAS_S:
		return True
	return _rota(path) in _ROTAS_CONHECIDAS


def limpar_mapa():
	global _ROTAS_CONHECIDAS
	_ROTAS_CONHECIDAS = None
	frappe.cache.delete_value(CHAVE_MAPA)


def pagina(nome: str):
	return frappe.db.get_value("Builder Page", nome, CAMPOS_PAGINA, as_dict=True) if nome else None


def servivel(p) -> bool:
	"""O Builder serve a página na rota dela (publicada ou em staging), sem login nem rota dinâmica."""
	return bool(
		p and p.get("route") and (p.get("published") or p.get("staging"))
		and not p.get("dynamic_route") and not p.get("authenticated_access")
	)


def _rota(r: str) -> str:
	return (r or "").strip("/ ").lower()


def montar_mapa() -> dict:
	"""{rota de entrada: teste}. Só entra teste cuja controle e variantes estão servíveis."""
	mapa = {}
	testes = frappe.get_all(
		TESTE,
		filters={"status": ["in", ATIVOS]},
		fields=["name", "status", "pagina_entrada", "seletor_cta", "vencedora", "servir_vencedora", "encerrado_em"],
	)
	# Na mesma URL, o teste rodando vence o encerrado; entre encerrados, o mais recente.
	testes.sort(key=lambda t: (t.status == "Rodando", str(t.encerrado_em or "")))
	for t in testes:
		entrada = pagina(t.pagina_entrada)
		if not servivel(entrada):
			continue
		linhas = frappe.get_all(
			VARIANTE,
			filters={"parent": t.name, "parenttype": TESTE},
			fields=["chave", "pagina", "peso"],
			order_by="idx asc",
		)
		variantes = []
		for v in linhas:
			p = pagina(v.pagina)
			if servivel(p):
				variantes.append({"chave": v.chave, "rota": p.route.strip("/"), "peso": cint(v.peso)})
		if t.status == "Encerrado":
			alvo = next((v for v in variantes if v["chave"] == t.vencedora), None)
			if cint(t.servir_vencedora) and alvo and alvo["chave"] != "a":
				mapa[_rota(entrada.route)] = {"nome": t.name, "status": "Encerrado", "rota": alvo["rota"]}
			continue
		if len(variantes) < 2 or variantes[0]["chave"] != "a" or len(variantes) != len(linhas):
			continue
		mapa[_rota(entrada.route)] = {
			"nome": t.name,
			"status": "Rodando",
			"seletor": t.seletor_cta or "",
			"variantes": variantes,
		}
	# Páginas de obrigado: a venda conta para quem está no teste e chega nelas, venha de qualquer
	# gateway. Teste pausado segue contando a venda de quem viu a página antes da pausa.
	for t in frappe.get_all(
		TESTE, filters={"status": ["in", ("Rodando", "Pausado")], "pagina_obrigado": ["is", "set"]},
		fields=["name", "pagina_obrigado"],
	):
		p = pagina(t.pagina_obrigado)
		rota = _rota(p.route) if servivel(p) else ""
		if not rota or (rota in mapa and mapa[rota]["status"] != "Obrigado"):
			continue
		mapa.setdefault(rota, {"status": "Obrigado", "testes": []})["testes"].append(t.name)
	return mapa


def teste_rodando(nome: str):
	return next(
		(t for t in obter_mapa().values() if t.get("nome") == nome and t["status"] == "Rodando"), None
	)


# ---------------------------------------------------------------- pedido de página


def escolher(path: str):
	"""Rota a renderizar para este pedido, ou None para seguir o caminho padrão."""
	mapa = obter_mapa()
	if not mapa:
		return None
	t = mapa.get(_rota(path))
	if not t:
		return None
	if t["status"] == "Obrigado":
		frappe.local.mm_ab_obrigado = list(t["testes"])
		return None
	if t["status"] == "Encerrado":
		return t["rota"]

	headers = frappe.local.response_headers
	headers["X-From-Cache"] = "False"
	req = frappe.request
	chaves = {v["chave"]: v for v in t["variantes"]}
	forcada = ((req.args.get("mm_ab") if req else "") or "").strip().lower()
	rastrear = True
	if forcada in chaves:
		chave, rastrear = forcada, False
	elif req is None or req.method != "GET" or nucleo.eh_robo(req.headers.get("User-Agent")):
		chave, rastrear = "a", False
	else:
		_, atribuicoes = nucleo.ler_cookie(req.headers.get("X-MM-AB") or req.cookies.get(nucleo.COOKIE))
		chave = atribuicoes.get(t["nome"])
		if chave not in chaves:
			base = nucleo.semente(req.headers, req.remote_addr)
			chave = nucleo.sortear(t["nome"], base, [(v["chave"], v["peso"]) for v in t["variantes"]])
		if frappe.session.user != "Guest":
			rastrear = False
	frappe.local.mm_ab = {"teste": t["nome"], "variante": chave, "rastrear": rastrear, "seletor": t["seletor"]}
	headers["X-MM-AB-Variante"] = f"{t['nome']}.{chave}"
	return chaves[chave]["rota"]


def depois(response, request):
	ctx = getattr(frappe.local, "mm_ab", None)
	if ctx:
		# o navegador não guarda a página em teste: a próxima visita passa pelo sorteio/cookie
		frappe.local.response_headers["Cache-Control"] = "no-store"
		if (
			ctx["rastrear"]
			and response is not None
			and response.status_code == 200
			and (response.mimetype or "") == "text/html"
		):
			html = response.get_data(as_text=True)
			i = html.rfind("</body>")
			if i >= 0:
				assinatura = assinar(ctx["teste"], ctx["variante"])
				tag = nucleo.script(ctx["teste"], ctx["variante"], ctx["seletor"], assinatura)
				response.set_data(html[:i] + tag + html[i:])
		return
	obrigado = getattr(frappe.local, "mm_ab_obrigado", None)
	if (
		obrigado
		and response is not None
		and response.status_code == 200
		and (response.mimetype or "") == "text/html"
	):
		html = response.get_data(as_text=True)
		i = html.rfind("</body>")
		if i >= 0:
			tag = nucleo.script_obrigado([(t, assinar(t, "obrigado")) for t in obrigado])
			response.set_data(html[:i] + tag + html[i:])
		return
	if (
		request is not None
		and response is not None
		and request.method == "POST"
		and response.status_code == 200
		and request.path in FORMULARIOS
	):
		_conversao_formulario(request, response)


def _conversao_formulario(request, response):
	try:
		corpo = json.loads(response.get_data(as_text=True) or "{}")
	except ValueError:
		return
	mensagem = corpo.get("message") if isinstance(corpo, dict) else None
	if isinstance(mensagem, dict) and mensagem.get("ok") is False:
		return
	visitante, atribuicoes = nucleo.ler_cookie(request.cookies.get(nucleo.COOKIE))
	if not visitante or not atribuicoes:
		return
	t = obter_mapa().get(_rota(urlparse(request.headers.get("Referer") or "").path))
	if not t or t["status"] != "Rodando" or t["nome"] not in atribuicoes:
		return
	if registrar(t["nome"], atribuicoes[t["nome"]], visitante, "formulario"):
		frappe.db.commit()


# ---------------------------------------------------------------- eventos


def _segredo() -> bytes:
	from frappe.utils.password import get_encryption_key

	return get_encryption_key().encode()


def assinar(teste: str, variante: str, dia: int | None = None) -> str:
	"""Prova de que o servidor entregou esta variante deste teste (vale VALIDADE_ASSINATURA_DIAS)."""
	dia = int(time.time() // 86400) if dia is None else dia
	digest = hmac.new(_segredo(), f"{teste}.{variante}.{dia}".encode(), hashlib.sha256).hexdigest()[:24]
	return f"{dia}.{digest}"


def assinatura_valida(teste: str, variante: str, k) -> bool:
	try:
		dia = int(str(k or "").split(".", 1)[0])
	except ValueError:
		return False
	hoje = int(time.time() // 86400)
	if not hoje - VALIDADE_ASSINATURA_DIAS <= dia <= hoje:
		return False
	return hmac.compare_digest(assinar(teste, variante, dia), str(k))


def venda_da_pagina_de_obrigado(teste, visitante) -> bool:
	"""Venda vista na página de obrigado: só conta para quem visitou o teste (herda a variante)."""
	primeira = frappe.db.get_value(EVENTO, {"chave": f"{teste}|{visitante}|visita"}, "variante")
	if not primeira:
		return False
	return _inserir(teste, primeira, visitante, "venda", None, None)


def registrar(teste, variante, visitante, tipo, token=None, utm=None) -> bool:
	"""Grava um evento por visitante e tipo. A conversão herda a variante da primeira visita.
	Clique no checkout de quem já tem o evento checkout não conta de novo, mas o token novo
	fica guardado (evento "token"): a venda pode vir desse clique."""
	if tipo != "visita":
		primeira = frappe.db.get_value(EVENTO, {"chave": f"{teste}|{visitante}|visita"}, "variante")
		if primeira:
			variante = primeira
		else:
			_inserir(teste, variante, visitante, "visita", None, utm)
	novo = _inserir(teste, variante, visitante, tipo, token, utm)
	if not novo and tipo == "checkout" and token:
		_guardar_token(teste, variante, visitante, token, utm)
	return novo


def _guardar_token(teste, variante, visitante, token, utm=None) -> bool:
	"""Token de mais um clique no checkout. Um registro por token e teste (o primeiro visitante
	fica com ele), até TOKENS_POR_VISITANTE por visitante. Não entra na conta da conversão."""
	if frappe.db.exists(EVENTO, {"teste": teste, "token": token, "tipo": ["in", COM_TOKEN]}):
		return False
	if frappe.db.count(EVENTO, {"teste": teste, "visitante": visitante, "tipo": "token"}) >= TOKENS_POR_VISITANTE:
		return False
	return _inserir(teste, variante, visitante, "token", token, utm)


def _inserir(teste, variante, visitante, tipo, token, utm) -> bool:
	chave = f"{teste}|{visitante}|{tipo}" + (f"|{token}" if tipo == "token" else "")
	if frappe.db.exists(EVENTO, {"chave": chave}):
		return False
	doc = frappe.get_doc(
		{
			"doctype": EVENTO,
			"teste": teste,
			"variante": variante,
			"visitante": visitante,
			"tipo": tipo,
			"chave": chave,
			"token": token,
			**{k: v for k, v in (utm or {}).items() if k in UTM},
		}
	)
	try:
		doc.insert(ignore_permissions=True)
	except (frappe.UniqueValidationError, frappe.DuplicateEntryError):
		return False
	return True


# ---------------------------------------------------------------- venda (bin/mm-ab-vendas.py)


def _itens(vendas) -> list:
	"""[{"teste", "token"}] válidos. Teste e token andam juntos: o token é de uma jornada,
	e nenhuma operação toca evento de outro teste."""
	if isinstance(vendas, str):
		vendas = json.loads(vendas)
	itens = []
	for venda in vendas or []:
		teste = str((venda or {}).get("teste") or "")
		token = str((venda or {}).get("token") or "")
		if nucleo.TESTE_RE.match(teste) and nucleo.TOKEN_RE.match(token):
			itens.append((teste, token))
	return itens


def tokens_pendentes(dias: int = 60) -> list:
	"""Tokens de jornada dos cliques no checkout (o do evento checkout e os dos eventos token) de
	visitantes que ainda não têm venda registrada.
	Cada item: {"teste", "token", "produto"}; produto vazio = o teste não restringe o produto.
	O host cruza com as vendas pagas da Eduzz (mkt.eduzz_api_sales) e devolve em registrar_vendas."""
	linhas = frappe.db.sql(
		"""select distinct c.teste, c.token, ifnull(t.produto_eduzz, '') from `tabMM Teste AB Evento` c
		join `tabMM Teste AB` t on t.name = c.teste
		where c.tipo in ('checkout', 'token') and ifnull(c.token, '') != ''
		  and c.creation >= now() - interval %s day
		  and t.status in ('Rodando', 'Pausado', 'Encerrado')
		  and not exists (select 1 from `tabMM Teste AB Evento` v
		    where v.teste = c.teste and v.visitante = c.visitante and v.tipo = 'venda')""",
		cint(dias),
	)
	return [{"teste": teste, "token": token, "produto": (produto or "").strip()} for teste, token, produto in linhas]


def tokens_vendidos(dias: int = 60) -> list:
	"""Vendas já registradas, para o host conferir se continuam pagas. Itens como em tokens_pendentes."""
	linhas = frappe.db.sql(
		"""select distinct v.teste, v.token, ifnull(t.produto_eduzz, '') from `tabMM Teste AB Evento` v
		join `tabMM Teste AB` t on t.name = v.teste
		where v.tipo = 'venda' and ifnull(v.token, '') != '' and v.creation >= now() - interval %s day""",
		cint(dias),
	)
	return [{"teste": teste, "token": token, "produto": (produto or "").strip()} for teste, token, produto in linhas]


def registrar_vendas(vendas) -> dict:
	"""vendas: [{"teste", "token"}]. Um evento venda por visitante, na variante da primeira visita.
	O token pode ser o de qualquer clique do visitante no checkout (evento checkout ou token)."""
	itens = _itens(vendas)
	novas = 0
	for teste, token in itens:
		clique = frappe.db.get_value(
			EVENTO, {"teste": teste, "tipo": ["in", COM_TOKEN], "token": token}, ["variante", "visitante"], as_dict=True
		)
		if clique and registrar(teste, clique.variante, clique.visitante, "venda", token):
			novas += 1
	frappe.db.commit()
	return {"recebidas": len(itens), "novas": novas}


def desfazer_vendas(vendas) -> dict:
	"""vendas: [{"teste", "token"}] cuja venda deixou de estar paga na Eduzz. O evento venda vira
	estorno só naquele teste: o registro fica e sai da conta. Se o visitante comprar de novo, entra outra venda."""
	itens = _itens(vendas)
	desfeitas = 0
	for teste, token in itens:
		for nome, visitante in frappe.db.sql(
			"select name, visitante from `tabMM Teste AB Evento` where teste = %s and tipo = 'venda' and token = %s",
			(teste, token),
		):
			frappe.db.set_value(EVENTO, nome, {"tipo": "estorno", "chave": f"{teste}|{visitante}|estorno|{nome}"})
			desfeitas += 1
	frappe.db.commit()
	return {"recebidas": len(itens), "desfeitas": desfeitas}


def ligar_token(teste: str, visitante: str, token: str, motivo: str) -> dict:
	"""Liga à mão o token de um clique no checkout que o servidor não guardou (antes da correção de
	05/12/2026) ao visitante que já tem o evento checkout no teste. Pelo mesmo caminho do clique:
	grava o evento token, nunca a venda; a venda vem do mm-ab-vendas. O motivo (evidência e quem
	autorizou) vira comentário no teste.
	bench --site X execute mm_builder.ab.ligar_token --kwargs '{"teste", "visitante", "token", "motivo"}'"""
	if not (
		nucleo.TESTE_RE.match(teste or "") and nucleo.VISITANTE_RE.match(visitante or "") and nucleo.TOKEN_RE.match(token or "")
	):
		frappe.throw("teste, visitante ou token inválido")
	if len((motivo or "").strip()) < 20:
		frappe.throw("motivo: escreva a evidência e quem autorizou")
	variante = frappe.db.get_value(EVENTO, {"chave": f"{teste}|{visitante}|checkout"}, "variante")
	if not variante:
		frappe.throw("o visitante não tem clique no checkout deste teste")
	dono = frappe.db.get_value(EVENTO, {"teste": teste, "token": token, "tipo": ["in", COM_TOKEN]}, "visitante")
	if dono:
		return {"novo": 0, "ja_ligado": "ao mesmo visitante" if dono == visitante else "a outro visitante"}
	novo = _guardar_token(teste, variante, visitante, token)
	if novo:
		frappe.get_doc(TESTE, teste).add_comment(
			"Info", f"Token …{token[-4:]} ligado à mão ao visitante {visitante[:8]}… (variante {variante.upper()}). {motivo}"
		)
	frappe.db.commit()
	return {"novo": int(novo), "variante": variante}


# ---------------------------------------------------------------- leitura


def resultado(doc) -> dict:
	linhas = frappe.db.sql(
		"select variante, tipo, count(*) from `tabMM Teste AB Evento` where teste=%s group by variante, tipo",
		doc.name,
	)
	contagem = {}
	for variante, tipo, n in linhas:
		contagem.setdefault(variante, {})[tipo] = n
	variantes = [{"chave": v.chave, "pagina": v.pagina, "rota": v.rota, "peso": cint(v.peso)} for v in doc.variantes]
	saida = estatistica.resumo(variantes, contagem, doc.conversao or "checkout")
	saida.update(teste=doc.name, titulo=doc.titulo, status=doc.status, vencedora=doc.vencedora)
	return saida


def status(teste: str):
	"""Para o terminal: bench --site X execute mm_builder.ab.status --args "['AB-0001']"."""
	return resultado(frappe.get_doc(TESTE, teste))


# ---------------------------------------------------------------- manutenção


def pagina_mudou(doc, method=None):
	"""Página de um teste mudou: refaz o mapa. Se ela deixou de ser servível, pausa o teste;
	se o conteúdo publicado ou os scripts mudaram com o teste rodando, registra no teste.
	O rascunho (autosave do editor) não conta: ele muda draft_blocks, não blocks."""
	testes = set(frappe.get_all(VARIANTE, filters={"pagina": doc.name, "parenttype": TESTE}, pluck="parent"))
	testes.update(frappe.get_all(TESTE, filters={"pagina_entrada": doc.name}, pluck="name"))
	if not testes:
		return
	ativos = frappe.get_all(TESTE, filters={"name": ["in", list(testes)], "status": ["in", ATIVOS]}, fields=["name", "status"])
	if not ativos:
		return
	quebrou = method == "on_trash" or not servivel(doc.as_dict())
	mudou = []
	antes = doc.get_doc_before_save() if method != "on_trash" else None
	if antes is not None:
		mudou = [c for c in CAMPOS_CONTEUDO if (antes.get(c) or "") != (doc.get(c) or "")]
	for t in ativos:
		if t.status != "Rodando":
			continue
		if quebrou:
			frappe.db.set_value(TESTE, t.name, "status", "Pausado")
			frappe.get_doc(TESTE, t.name).add_comment(
				"Info", f"Pausado sozinho: a página {doc.name} deixou de estar publicada (ou foi apagada)."
			)
		elif mudou:
			frappe.get_doc(TESTE, t.name).add_comment(
				"Info",
				f"Com o teste rodando, a página {doc.name} mudou ({', '.join(mudou)}). Leia o resultado sabendo disso.",
			)
	limpar_mapa()


def recarregar_hooks():
	"""Depois de atualizar o código: os processos releem os hooks sem limpar o cache das páginas."""
	frappe.client_cache.delete_value("app_hooks")
	limpar_mapa()


def pausar_todos():
	"""Emergência: bench --site X execute mm_builder.ab.pausar_todos"""
	nomes = frappe.get_all(TESTE, filters={"status": "Rodando"}, pluck="name")
	for nome in nomes:
		frappe.db.set_value(TESTE, nome, "status", "Pausado")
	frappe.db.commit()
	limpar_mapa()
	return nomes
