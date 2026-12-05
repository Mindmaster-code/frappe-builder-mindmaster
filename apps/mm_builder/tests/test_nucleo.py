"""Testes puros (sem Frappe): python3 -I -m unittest discover -s tests"""

import sys
import unittest
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mm_builder import estatistica, nucleo  # noqa: E402

CHROME = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 330.0"


class Cookie(unittest.TestCase):
	def test_le_visitante_e_atribuicoes(self):
		vid, atrib = nucleo.ler_cookie("m3k9x2abcdef~AB-0001.b~AB-0002.a")
		self.assertEqual(vid, "m3k9x2abcdef")
		self.assertEqual(atrib, {"AB-0001": "b", "AB-0002": "a"})

	def test_ignora_lixo(self):
		vid, atrib = nucleo.ler_cookie("x~AB-1.b~AB-0003.zz~<script>~AB-0004.c")
		self.assertIsNone(vid)
		self.assertEqual(atrib, {"AB-0004": "c"})

	def test_vazio(self):
		self.assertEqual(nucleo.ler_cookie(None), (None, {}))


class Sorteio(unittest.TestCase):
	def test_deterministico(self):
		v = [("a", 50), ("b", 50)]
		self.assertEqual(nucleo.sortear("AB-0001", "1.2.3.4|ua", v), nucleo.sortear("AB-0001", "1.2.3.4|ua", v))

	def test_divide_perto_dos_pesos(self):
		for pesos in ([("a", 50), ("b", 50)], [("a", 25), ("b", 75)], [("a", 1), ("b", 1), ("c", 1)]):
			total = sum(p for _, p in pesos)
			cont = Counter(nucleo.sortear("AB-0007", f"10.0.{i // 256}.{i % 256}|{CHROME}", pesos) for i in range(20000))
			for chave, peso in pesos:
				self.assertAlmostEqual(cont[chave] / 20000, peso / total, delta=0.02)

	def test_peso_zero_nao_recebe(self):
		cont = Counter(nucleo.sortear("AB-0001", str(i), [("a", 1), ("b", 0)]) for i in range(500))
		self.assertEqual(cont["b"], 0)


class Robo(unittest.TestCase):
	def test_robos(self):
		for ua in ("", "Googlebot/2.1", "curl/8.5.0", "facebookexternalhit/1.1", "python-requests/2.31", "WhatsApp/2.23"):
			self.assertTrue(nucleo.eh_robo(ua), ua)

	def test_pessoas(self):
		self.assertFalse(nucleo.eh_robo(CHROME))
		self.assertFalse(nucleo.eh_robo("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36"))


class Semente(unittest.TestCase):
	def test_ip_da_cloudflare_vence(self):
		h = {"CF-Connecting-IP": "200.1.1.1", "X-Forwarded-For": "9.9.9.9, 10.0.0.1", "User-Agent": "ua"}
		self.assertEqual(nucleo.semente(h, "127.0.0.1"), "200.1.1.1|ua")
		self.assertEqual(nucleo.semente({"X-Forwarded-For": "9.9.9.9, 1.1.1.1"}, "127.0.0.1"), "9.9.9.9|")
		self.assertEqual(nucleo.semente({}, "127.0.0.1"), "127.0.0.1|")


class Script(unittest.TestCase):
	def test_config_e_escape(self):
		s = nucleo.script("AB-0001", "b", "</script><x>")
		self.assertTrue(s.startswith('<script data-mm-ab="1">'))
		self.assertIn('"t":"AB-0001","v":"b"', s)
		self.assertEqual(s.count("</script>"), 1)
		self.assertLess(len(s), 2600)


class ScriptObrigado(unittest.TestCase):
	def test_config_e_escape(self):
		s = nucleo.script_obrigado([("AB-0001", "20791.abc"), ("AB-0002", "</script>")])
		self.assertTrue(s.startswith('<script data-mm-ab-obrigado="1">'))
		self.assertIn('["AB-0001","20791.abc"]', s)
		self.assertEqual(s.count("</script>"), 1)
		self.assertIn('tipo:"venda"', s)


class Estatistica(unittest.TestCase):
	def test_wilson(self):
		baixo, alto = estatistica.wilson(10, 100)
		self.assertAlmostEqual(baixo, 0.0552, places=3)
		self.assertAlmostEqual(alto, 0.1744, places=3)
		self.assertEqual(estatistica.wilson(0, 0), (0.0, 0.0))

	def test_p_valor(self):
		self.assertAlmostEqual(estatistica.p_valor(120, 1000, 100, 1000), 0.1529, places=3)
		self.assertIsNone(estatistica.p_valor(1, 0, 1, 10))

	def test_qui2(self):
		self.assertAlmostEqual(estatistica.qui2_cauda(3.841, 1), 0.05, places=3)
		self.assertAlmostEqual(estatistica.qui2_cauda(5.991, 2), 0.05, places=3)
		self.assertAlmostEqual(estatistica.qui2_cauda(7.815, 3), 0.05, places=2)

	def test_srm(self):
		self.assertGreater(estatistica.srm([500, 505], [50, 50]), 0.5)
		self.assertLess(estatistica.srm([500, 600], [50, 50]), 0.01)
		self.assertIsNone(estatistica.srm([0, 0], [50, 50]))

	def test_resumo(self):
		variantes = [{"chave": "a", "peso": 50}, {"chave": "b", "peso": 50}]
		contagem = {"a": {"visita": 1000, "checkout": 100}, "b": {"visita": 1000, "checkout": 120}}
		r = estatistica.resumo(variantes, contagem, "checkout")
		a, b = r["variantes"]
		self.assertEqual((a["visitantes"], a["conversoes"]), (1000, 100))
		self.assertAlmostEqual(b["uplift"], 0.2)
		self.assertAlmostEqual(b["p_valor"], 0.1529, places=3)
		self.assertFalse(r["cedo_demais"])
		self.assertFalse(r["srm_alerta"])


if __name__ == "__main__":
	unittest.main()
