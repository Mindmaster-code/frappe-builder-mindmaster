"""Estatística do teste A/B, sem dependências.

Teste z de duas proporções e intervalo de confiança, com Wilson no
lugar do intervalo normal e qui-quadrado na divisão desequilibrada (SRM).
"""

import math

Z95 = 1.959963984540054
TIPOS_CONVERSAO = ("checkout", "cta", "formulario", "venda")
MINIMO_VISITANTES = 100
MINIMO_CONVERSOES = 10


def wilson(sucessos: int, total: int, z: float = Z95) -> tuple:
	if not total:
		return 0.0, 0.0
	p = sucessos / total
	den = 1 + z * z / total
	centro = (p + z * z / (2 * total)) / den
	margem = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / den
	return max(0.0, centro - margem), min(1.0, centro + margem)


def p_valor(c1: int, n1: int, c2: int, n2: int):
	"""Teste z de duas proporções, bicaudal. None sem dados."""
	if not n1 or not n2:
		return None
	agrupada = (c1 + c2) / (n1 + n2)
	den = math.sqrt(agrupada * (1 - agrupada) * (1 / n1 + 1 / n2))
	if not den:
		return 1.0
	z = (c1 / n1 - c2 / n2) / den
	return math.erfc(abs(z) / math.sqrt(2))


def qui2_cauda(x: float, gl: int) -> float:
	"""P(X >= x) para qui-quadrado com gl graus de liberdade."""
	if x <= 0:
		return 1.0
	if gl == 1:
		return math.erfc(math.sqrt(x / 2))
	if gl == 2:
		return math.exp(-x / 2)
	# Wilson-Hilferty: boa aproximação para gl >= 3
	z = ((x / gl) ** (1 / 3) - (1 - 2 / (9 * gl))) / math.sqrt(2 / (9 * gl))
	return 0.5 * math.erfc(z / math.sqrt(2))


def srm(observados, pesos):
	"""p-valor da divisão observada contra os pesos. None sem dados."""
	total = sum(observados)
	soma_pesos = sum(pesos)
	if total < 1 or not soma_pesos or len(observados) < 2:
		return None
	x = 0.0
	for o, w in zip(observados, pesos):
		esperado = total * w / soma_pesos
		if esperado:
			x += (o - esperado) ** 2 / esperado
	return qui2_cauda(x, len(observados) - 1)


def resumo(variantes, contagem: dict, meta: str) -> dict:
	"""variantes: [{chave, pagina, rota, peso}] com a controle (a) primeiro.
	contagem: {chave: {tipo: visitantes únicos}}."""
	linhas = []
	for v in variantes:
		c = contagem.get(v["chave"], {})
		n = int(c.get("visita", 0))
		k = int(c.get(meta, 0))
		baixo, alto = wilson(k, n)
		linha = dict(v)
		linha.update(
			visitantes=n,
			conversoes=k,
			taxa=(k / n) if n else 0.0,
			ic=[baixo, alto],
			uplift=None,
			p_valor=None,
			**{tipo: int(c.get(tipo, 0)) for tipo in TIPOS_CONVERSAO},
		)
		linhas.append(linha)
	if linhas:
		base = linhas[0]
		for linha in linhas[1:]:
			if base["taxa"]:
				linha["uplift"] = linha["taxa"] / base["taxa"] - 1
			linha["p_valor"] = p_valor(
				linha["conversoes"], linha["visitantes"], base["conversoes"], base["visitantes"]
			)
	p_srm = srm([l["visitantes"] for l in linhas], [l.get("peso") or 0 for l in linhas])
	return {
		"meta": meta,
		"variantes": linhas,
		"total_visitantes": sum(l["visitantes"] for l in linhas),
		"srm_p": p_srm,
		"srm_alerta": p_srm is not None and p_srm < 0.001,
		"cedo_demais": any(
			l["visitantes"] < MINIMO_VISITANTES or l["conversoes"] < MINIMO_CONVERSOES for l in linhas
		),
	}
