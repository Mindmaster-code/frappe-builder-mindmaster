"""Regras puras do teste A/B, sem Frappe: testáveis com python puro (tests/)."""

import hashlib
import json
import re

VISITANTE_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
TESTE_RE = re.compile(r"^AB-\d{4,}$")
CHAVE_RE = re.compile(r"^[a-z]$")
TOKEN_RE = re.compile(r"^mpoj_[0-9a-f]{32}$")
ROBO_RE = re.compile(
	r"bot|crawler|spider|bingpreview|slurp|baiduspider|yandex|headlesschrome|phantomjs|"
	r"pingdom|uptime|lighthouse|facebookexternalhit|whatsapp|telegram|preview|"
	r"python-requests|python-urllib|curl/|wget|go-http-client|axios|node-fetch|okhttp",
	re.IGNORECASE,
)
COOKIE = "mm_ab"


def eh_robo(user_agent) -> bool:
	ua = (user_agent or "").strip()
	return not ua or bool(ROBO_RE.search(ua))


def ler_cookie(valor) -> tuple:
	"""'<visitante>~AB-0001.b~AB-0002.a' -> ('<visitante>', {'AB-0001': 'b', 'AB-0002': 'a'})."""
	partes = (valor or "").strip().split("~")
	visitante = partes[0] if partes and VISITANTE_RE.match(partes[0]) else None
	atribuicoes = {}
	for parte in partes[1:]:
		nome, _, chave = parte.rpartition(".")
		if TESTE_RE.match(nome) and CHAVE_RE.match(chave):
			atribuicoes[nome] = chave
	return visitante, atribuicoes


def semente(headers, remote_addr) -> str:
	"""IP real (Cloudflare, depois X-Forwarded-For) + navegador. Estável sem cookie."""
	ip = (headers.get("CF-Connecting-IP") or "").strip()
	if not ip:
		ip = (headers.get("X-Forwarded-For") or "").split(",", 1)[0].strip()
	return f"{ip or remote_addr or ''}|{headers.get('User-Agent') or ''}"


def sortear(teste: str, base: str, variantes) -> str:
	"""Escolha ponderada e determinística. variantes: [(chave, peso)], peso > 0."""
	validas = [(c, int(p)) for c, p in variantes if int(p or 0) > 0]
	total = sum(p for _, p in validas)
	if not total:
		return variantes[0][0]
	ponto = int(hashlib.sha256(f"{teste}|{base}".encode()).hexdigest()[:12], 16) % total
	acumulado = 0
	for chave, peso in validas:
		acumulado += peso
		if ponto < acumulado:
			return chave
	return validas[-1][0]


# Roda no fim do <body> da página em teste. Grava a atribuição no cookie (o nginx
# esconde Set-Cookie), conta a visita uma vez por visitante e a primeira conversão.
# Escuta o clique na fase de bolha: o mpo-meta-track decora o link do checkout na
# captura, então aqui o token de jornada (mpoj_...) já está no utm_content.
# No checkout, manda também cada token novo (o mpo-meta-track troca o token a cada
# carga da página): a venda pode vir de qualquer clique. O servidor conta o checkout
# uma vez por visitante e guarda os tokens seguintes como evento "token".
_JS = r"""(function(){try{
var C=__CFG__,E=location.origin+"/api/method/mm_builder.api.evento",R=/^[A-Za-z0-9_-]{8,40}$/;
function ls(k,v){try{if(v===undefined)return localStorage.getItem(k);localStorage.setItem(k,v)}catch(e){}return null}
var m=document.cookie.match(/(?:^|;\s*)mm_ab=([^;]*)/),p=m?m[1].split("~"):[];
var vid=ls("mm_vid");if(!R.test(vid||""))vid=R.test(p[0]||"")?p[0]:Date.now().toString(36)+Math.random().toString(36).slice(2,12);ls("mm_vid",vid);
var a=p.slice(1).filter(function(x){return /^AB-\d+\.[a-z]$/.test(x)&&x.indexOf(C.t+".")!==0});a.push(C.t+"."+C.v);
document.cookie="mm_ab="+[vid].concat(a.slice(-8)).join("~")+";path=/;max-age=7776000;SameSite=Lax"+(location.protocol==="https:"?";Secure":"");
if(navigator.webdriver)return;
var q=new URLSearchParams(location.search),u={};
["utm_source","utm_medium","utm_campaign","utm_content","utm_term"].forEach(function(k){var x=q.get(k);if(x)u[k]=x.slice(0,140)});
function send(t,x){var b={teste:C.t,variante:C.v,k:C.k,visitante:vid,tipo:t},k;for(k in u)b[k]=u[k];for(k in x||{})b[k]=x[k];
try{fetch(E,{method:"POST",keepalive:true,credentials:"same-origin",headers:{"Content-Type":"application/json"},body:JSON.stringify(b)}).catch(function(){})}catch(e){}}
function visita(){var k="mm_ab_v:"+C.t+"."+vid;if(ls(k))return;ls(k,"1");send("visita")}
if(document.prerendering)document.addEventListener("prerenderingchange",visita,{once:true});else visita();
var H=/(^|\.)(eduzz\.com|pagar\.me|hotmart\.com)$/i,f={};
function clique(ev){try{if(ev.type==="auxclick"&&ev.button!==1)return;
var el=ev.target&&ev.target.closest&&ev.target.closest("a[href],[data-mm-checkout]"+(C.s?","+C.s:""));if(!el)return;
var l=null,t=null;try{l=new URL(el.getAttribute("href")||"",location.href)}catch(e){}
if(el.hasAttribute("data-mm-checkout")||(l&&H.test(l.hostname)))t="checkout";else if(C.s&&el.matches(C.s))t="cta";
if(!t)return;var j=l&&(l.searchParams.get("utm_content")||"").match(/mpoj_[0-9a-f]{32}/),g=t==="checkout"&&j?j[0]:t;
if(f[g])return;f[t]=f[g]=1;send(t,j?{token:j[0]}:{})}catch(e){}}
document.addEventListener("click",clique);document.addEventListener("auxclick",clique);
}catch(e){}})();"""


def script(teste: str, variante: str, seletor: str = "", assinatura: str = "") -> str:
	cfg = json.dumps({"t": teste, "v": variante, "k": assinatura, "s": seletor or ""}, separators=(",", ":"))
	cfg = cfg.replace("</", "<\\/")
	return '<script data-mm-ab="1">' + _JS.replace("__CFG__", cfg) + "</script>"


# Roda no fim do <body> da página de obrigado de um ou mais testes. Lê o cookie do teste (mesmo
# domínio das páginas de venda) e manda uma venda por visitante e teste, para quem tem atribuição.
# Vale para qualquer produto e gateway: basta o checkout mandar o comprador para esta página.
_JS_OBRIGADO = r"""(function(){try{
var C=__CFG__,E=location.origin+"/api/method/mm_builder.api.evento",R=/^[A-Za-z0-9_-]{8,40}$/;
if(navigator.webdriver)return;
var m=document.cookie.match(/(?:^|;\s*)mm_ab=([^;]*)/);if(!m)return;
var p=m[1].split("~"),vid=p[0];if(!R.test(vid||""))return;
C.forEach(function(x){var t=x[0],k=x[1],a=p.slice(1).filter(function(s){return s.indexOf(t+".")===0})[0];if(!a)return;
var chave="mm_ab_venda:"+t+"."+vid;try{if(localStorage.getItem(chave))return;localStorage.setItem(chave,"1")}catch(e){}
try{fetch(E,{method:"POST",keepalive:true,credentials:"same-origin",headers:{"Content-Type":"application/json"},
body:JSON.stringify({teste:t,variante:a.slice(t.length+1),k:k,visitante:vid,tipo:"venda"})}).catch(function(){})}catch(e){}})
}catch(e){}})();"""


def script_obrigado(testes) -> str:
	"""testes: [(nome do teste, assinatura da página de obrigado)]."""
	cfg = json.dumps([[t, k] for t, k in testes], separators=(",", ":")).replace("</", "<\\/")
	return '<script data-mm-ab-obrigado="1">' + _JS_OBRIGADO.replace("__CFG__", cfg) + "</script>"
