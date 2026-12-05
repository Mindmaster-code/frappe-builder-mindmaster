"""Venda de quem clicou mais de uma vez no checkout (caso do AB-0002, 05/12/2026).

O mpo-meta-track troca o token de jornada a cada carga da página. O visitante clicou, voltou,
recarregou e clicou de novo; comprou pelo segundo token, e o servidor só tinha o primeiro.
Aqui: o script injetado roda num navegador de mentira (node) e os envios dele passam pelo
ab.registrar real, sobre um Frappe de mentira em memória. Sem Frappe, sem banco.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


# ---------------------------------------------------------------- Frappe de mentira


class _Dict(dict):
	__getattr__ = dict.get


class _Erro(Exception):
	pass


class _Banco:
	def __init__(self):
		self.eventos = []
		self.comentarios = []

	@staticmethod
	def _casa(ev, filtros):
		for campo, valor in filtros.items():
			if isinstance(valor, list) and valor and valor[0] == "in":
				if ev.get(campo) not in valor[1]:
					return False
			elif ev.get(campo) != valor:
				return False
		return True

	def _achar(self, filtros):
		return [ev for ev in self.eventos if self._casa(ev, filtros)]

	def get_value(self, _dt, filtros, campos="name", as_dict=False):
		achados = self._achar(filtros)
		if not achados:
			return None
		ev = achados[0]
		if isinstance(campos, (list, tuple)):
			return _Dict({c: ev.get(c) for c in campos}) if as_dict else tuple(ev.get(c) for c in campos)
		return ev.get(campos)

	def exists(self, _dt, filtros):
		return bool(self._achar(filtros))

	def count(self, _dt, filtros):
		return len(self._achar(filtros))

	def sql(self, consulta, valores=None):
		# só o desfazer_vendas usa sql com esta forma
		assert "tipo = 'venda' and token = %s" in consulta
		teste, token = valores
		return [(ev["name"], ev["visitante"]) for ev in self._achar({"teste": teste, "tipo": "venda", "token": token})]

	def set_value(self, _dt, nome, valores):
		for ev in self.eventos:
			if ev["name"] == nome:
				ev.update(valores)

	def commit(self):
		pass


class _Doc:
	def __init__(self, banco, dados):
		self.banco, self.dados = banco, dados

	def insert(self, ignore_permissions=False):
		if any(ev["chave"] == self.dados["chave"] for ev in self.banco.eventos):
			raise _Erro("chave repetida")
		self.banco.eventos.append(dict(self.dados, name=len(self.banco.eventos) + 1))


class _Teste:
	def __init__(self, banco, nome):
		self.banco, self.nome = banco, nome

	def add_comment(self, tipo, texto):
		self.banco.comentarios.append((self.nome, tipo, texto))


def _frappe_de_mentira():
	frappe = types.ModuleType("frappe")
	frappe.db = _Banco()
	frappe.UniqueValidationError = frappe.DuplicateEntryError = frappe.ValidationError = _Erro

	def get_doc(dados, nome=None):
		return _Doc(frappe.db, dados) if isinstance(dados, dict) else _Teste(frappe.db, nome)

	def throw(msg, *a, **k):
		raise _Erro(msg)

	frappe.get_doc, frappe.throw = get_doc, throw
	utils = types.ModuleType("frappe.utils")
	utils.cint = lambda v: int(v or 0)
	frappe.utils = utils
	return frappe, utils


FRAPPE, UTILS = _frappe_de_mentira()
_antes = {k: sys.modules.get(k) for k in ("frappe", "frappe.utils")}
sys.modules["frappe"], sys.modules["frappe.utils"] = FRAPPE, UTILS
from mm_builder import ab, estatistica, nucleo  # noqa: E402

for _k, _v in _antes.items():
	if _v is None:
		sys.modules.pop(_k, None)
	else:
		sys.modules[_k] = _v

T = "AB-0099"
VID = "f2154cf1-visitante-de-prova"


def tok(n: int) -> str:
	return "mpoj_" + f"{n:032x}"


def checkout(token=None) -> str:
	conteudo = "ig__" + token if token else "ig"
	return f"https://sun.eduzz.com/XYZ?utm_source=ig&utm_content={conteudo}"


def limpar():
	FRAPPE.db.eventos.clear()
	FRAPPE.db.comentarios.clear()


def eventos(tipo=None, visitante=VID):
	return [ev for ev in FRAPPE.db.eventos if ev["visitante"] == visitante and (tipo is None or ev["tipo"] == tipo)]


def contagem():
	saida = {}
	for ev in FRAPPE.db.eventos:
		saida.setdefault(ev["variante"], {}).setdefault(ev["tipo"], 0)
		saida[ev["variante"]][ev["tipo"]] += 1
	return saida


# ---------------------------------------------------------------- servidor


class DoisCliquesNoServidor(unittest.TestCase):
	def setUp(self):
		limpar()
		ab.registrar(T, "b", VID, "visita")

	def test_segundo_clique_guarda_token_sem_contar_conversao(self):
		self.assertTrue(ab.registrar(T, "b", VID, "checkout", tok(1)))
		self.assertFalse(ab.registrar(T, "b", VID, "checkout", tok(2)))
		self.assertEqual([e["token"] for e in eventos("checkout")], [tok(1)])
		self.assertEqual([e["token"] for e in eventos("token")], [tok(2)])
		self.assertEqual(eventos("token")[0]["variante"], "b")
		# taxa, estatística e SRM: o evento token fica fora da conta
		variantes = [{"chave": "a", "peso": 50}, {"chave": "b", "peso": 50}]
		linha_b = estatistica.resumo(variantes, contagem(), "checkout")["variantes"][1]
		self.assertEqual((linha_b["visitantes"], linha_b["conversoes"], linha_b["checkout"]), (1, 1, 1))

	def test_venda_pelo_segundo_token_conta_uma_vez(self):
		ab.registrar(T, "b", VID, "checkout", tok(1))
		ab.registrar(T, "b", VID, "checkout", tok(2))
		self.assertEqual(ab.registrar_vendas([{"teste": T, "token": tok(2)}]), {"recebidas": 1, "novas": 1})
		self.assertEqual(ab.registrar_vendas([{"teste": T, "token": tok(2)}])["novas"], 0)
		self.assertEqual(ab.registrar_vendas([{"teste": T, "token": tok(1)}])["novas"], 0)
		vendas = eventos("venda")
		self.assertEqual(len(vendas), 1)
		self.assertEqual((vendas[0]["variante"], vendas[0]["token"]), ("b", tok(2)))

	def test_estorno_do_segundo_token(self):
		ab.registrar(T, "b", VID, "checkout", tok(1))
		ab.registrar(T, "b", VID, "checkout", tok(2))
		ab.registrar_vendas([{"teste": T, "token": tok(2)}])
		self.assertEqual(ab.desfazer_vendas([{"teste": T, "token": tok(2)}])["desfeitas"], 1)
		self.assertEqual(eventos("venda"), [])
		self.assertEqual(len(eventos("estorno")), 1)
		# comprou de novo: a venda volta a entrar
		self.assertEqual(ab.registrar_vendas([{"teste": T, "token": tok(2)}])["novas"], 1)

	def test_token_repetido_ou_igual_ao_do_checkout_nao_duplica(self):
		ab.registrar(T, "b", VID, "checkout", tok(1))
		ab.registrar(T, "b", VID, "checkout", tok(1))
		ab.registrar(T, "b", VID, "checkout", tok(2))
		ab.registrar(T, "b", VID, "checkout", tok(2))
		ab.registrar(T, "b", VID, "checkout", None)
		self.assertEqual(len(eventos("checkout")), 1)
		self.assertEqual([e["token"] for e in eventos("token")], [tok(2)])

	def test_primeiro_clique_sem_token(self):
		ab.registrar(T, "b", VID, "checkout", None)
		ab.registrar(T, "b", VID, "checkout", tok(3))
		self.assertEqual(ab.registrar_vendas([{"teste": T, "token": tok(3)}])["novas"], 1)

	def test_token_de_outro_visitante_fica_com_o_primeiro(self):
		ab.registrar(T, "b", VID, "checkout", tok(1))
		ab.registrar(T, "a", "outro-visitante-1", "checkout", tok(5))
		ab.registrar(T, "b", VID, "checkout", tok(5))
		self.assertEqual(eventos("token"), [])

	def test_teto_por_visitante(self):
		ab.registrar(T, "b", VID, "checkout", tok(1))
		for n in range(2, 2 + ab.TOKENS_POR_VISITANTE + 5):
			ab.registrar(T, "b", VID, "checkout", tok(n))
		self.assertEqual(len(eventos("token")), ab.TOKENS_POR_VISITANTE)


class LigarToken(unittest.TestCase):
	MOTIVO = "mesmo fbp, IP e UA em mpo_checkout_context; sim do dono"

	def setUp(self):
		limpar()

	def test_liga_a_quem_clicou_e_a_venda_vem_pelo_caminho_normal(self):
		ab.registrar(T, "b", VID, "checkout", tok(1))
		saida = ab.ligar_token(T, VID, tok(2), self.MOTIVO)
		self.assertEqual(saida, {"novo": 1, "variante": "b"})
		self.assertEqual(eventos("venda"), [])
		self.assertIn("…" + tok(2)[-4:], FRAPPE.db.comentarios[0][2])
		self.assertNotIn(tok(2), FRAPPE.db.comentarios[0][2])
		self.assertEqual(ab.ligar_token(T, VID, tok(2), self.MOTIVO), {"novo": 0, "ja_ligado": "ao mesmo visitante"})
		self.assertEqual(ab.registrar_vendas([{"teste": T, "token": tok(2)}])["novas"], 1)

	def test_recusa_sem_clique_sem_motivo_ou_dado_invalido(self):
		with self.assertRaises(_Erro):
			ab.ligar_token(T, VID, tok(2), self.MOTIVO)  # sem clique no checkout
		ab.registrar(T, "b", VID, "checkout", tok(1))
		for args in ((T, VID, tok(2), "curto"), (T, VID, "mpoj_xyz", self.MOTIVO), ("AB-1", VID, tok(2), self.MOTIVO)):
			with self.assertRaises(_Erro):
				ab.ligar_token(*args)
		self.assertEqual(eventos("token"), [])


# ---------------------------------------------------------------- navegador


@unittest.skipUnless(shutil.which("node"), "node ausente: o teste do script injetado não roda")
class DoisCliquesNoNavegador(unittest.TestCase):
	def rodar(self, roteiro):
		with tempfile.TemporaryDirectory() as pasta:
			script = Path(pasta) / "script.html"
			script.write_text(nucleo.script(T, "b", "", "20792.assinatura"))
			arquivo = Path(pasta) / "roteiro.json"
			arquivo.write_text(json.dumps(roteiro))
			saida = subprocess.run(
				["node", str(RAIZ / "tests" / "clique_checkout.js"), str(script), str(arquivo)],
				capture_output=True, text=True, timeout=30, check=True,
			)
		return json.loads(saida.stdout)

	def test_manda_cada_token_novo_na_mesma_pagina_e_na_recarga(self):
		cargas = self.rodar([
			[checkout(tok(1)), checkout(tok(1)), checkout(tok(2)), checkout(None)],
			[checkout(tok(3))],
		])
		primeira, recarga = cargas
		self.assertEqual([(e["tipo"], e.get("token")) for e in primeira],
						 [("visita", None), ("checkout", tok(1)), ("checkout", tok(2))])
		self.assertEqual([(e["tipo"], e.get("token")) for e in recarga], [("checkout", tok(3))])
		self.assertEqual(len({e["visitante"] for e in primeira + recarga}), 1)
		self.assertTrue(all(e["k"] == "20792.assinatura" and e["variante"] == "b" for e in primeira + recarga))

		# os envios passam pelo servidor: um checkout, dois tokens, venda pelo da recarga
		limpar()
		for e in primeira + recarga:
			ab.registrar(e["teste"], e["variante"], e["visitante"], e["tipo"], e.get("token"))
		vid = primeira[0]["visitante"]
		self.assertEqual(len(eventos("checkout", vid)), 1)
		self.assertEqual(sorted(e["token"] for e in eventos("token", vid)), [tok(2), tok(3)])
		self.assertEqual(ab.registrar_vendas([{"teste": T, "token": tok(3)}])["novas"], 1)

	def test_primeiro_clique_sem_token_nao_bloqueia_o_seguinte(self):
		(carga,) = self.rodar([[checkout(None), checkout(None), checkout(tok(4))]])
		self.assertEqual([(e["tipo"], e.get("token")) for e in carga],
						 [("visita", None), ("checkout", None), ("checkout", tok(4))])


if __name__ == "__main__":
	unittest.main()
