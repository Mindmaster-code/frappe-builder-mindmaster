import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, now_datetime

from mm_builder import ab

CAMPOS_CONFERENCIA = [*ab.CAMPOS_PAGINA, "head_html", "body_html", "page_data_script"]


class MMTesteAB(Document):
	def validate(self):
		self._normalizar_variantes()
		if self.pagina_obrigado and self.pagina_obrigado in {v.pagina for v in self.variantes}:
			frappe.throw(_("A página de obrigado não pode ser a original nem uma variante do teste."))
		antes = self.get_doc_before_save()
		if antes is None:
			if self.status != "Rascunho" and not self.flags.mm_transicao:
				self.status = "Rascunho"
			return
		if antes.status != self.status and not self.flags.mm_transicao:
			frappe.throw(_("Use Iniciar, Pausar e Encerrar para mudar o status."))
		if antes.status != "Rascunho" and _assinatura(antes) != _assinatura(self):
			frappe.throw(
				_("Com o teste iniciado, a página original, as variantes e os pesos não mudam. Encerre e crie outro teste.")
			)

	def _normalizar_variantes(self):
		"""A original vira a primeira linha (A); as chaves seguem a ordem; a rota vem da página."""
		entrada = self.pagina_entrada
		if not entrada:
			return
		if not any(v.pagina == entrada for v in self.variantes):
			self.append("variantes", {"pagina": entrada, "peso": 50})
		ordenadas = sorted(self.variantes, key=lambda v: (v.pagina != entrada, cint(v.idx)))
		vistas = set()
		for v in ordenadas:
			if v.pagina in vistas:
				frappe.throw(_("A página {0} aparece duas vezes nas variantes.").format(v.pagina))
			vistas.add(v.pagina)
		if len(ordenadas) > 26:
			frappe.throw(_("No máximo 26 variantes."))
		self.set("variantes", ordenadas)
		for i, v in enumerate(self.variantes):
			v.idx = i + 1
			v.chave = chr(ord("a") + i)
			v.rota = frappe.db.get_value("Builder Page", v.pagina, "route") or ""
			if not cint(v.peso):
				v.peso = 50
		self.rota_entrada = self.variantes[0].rota

	def on_update(self):
		ab.limpar_mapa()

	def on_trash(self):
		if self.status == "Rodando":
			frappe.throw(_("Pause ou encerre o teste antes de apagar."))
		frappe.db.delete(ab.EVENTO, {"teste": self.name})
		ab.limpar_mapa()

	# ------------------------------------------------------------ conferência

	def conferir(self) -> tuple:
		"""(problemas que impedem iniciar, avisos que não impedem)."""
		self._normalizar_variantes()
		problemas, avisos = [], []
		if len(self.variantes) < 2:
			problemas.append(_("Adicione pelo menos uma variante além da página original."))
		paginas = {}
		for v in self.variantes:
			rotulo = f"{v.chave.upper()} ({v.pagina})"
			p = frappe.db.get_value("Builder Page", v.pagina, CAMPOS_CONFERENCIA, as_dict=True)
			paginas[v.chave] = p
			if not p:
				problemas.append(_("{0}: a página não existe.").format(rotulo))
				continue
			if not (p.published or p.staging):
				problemas.append(_("{0}: publique a página (ou ponha em staging) antes de iniciar.").format(rotulo))
			if p.dynamic_route:
				problemas.append(_("{0}: página com rota dinâmica não entra em teste.").format(rotulo))
			if p.authenticated_access:
				problemas.append(_("{0}: página que exige login não entra em teste.").format(rotulo))
			if p.page_data_script:
				avisos.append(_("{0}: tem script de dados; renderiza a cada visita e fica mais lenta.").format(rotulo))
		if self.pagina_obrigado:
			obrigado = frappe.db.get_value("Builder Page", self.pagina_obrigado, ab.CAMPOS_PAGINA, as_dict=True)
			if not ab.servivel(obrigado):
				avisos.append(_("A página de obrigado não está publicada: a venda só conta depois de publicá-la."))
		elif self.conversao == "venda" and not self.produto_eduzz:
			avisos.append(_("A conversão é venda, mas não há página de obrigado: escolha a página para onde o checkout manda depois da compra."))
		minhas = {v.pagina for v in self.variantes}
		for outro in frappe.get_all(ab.TESTE, filters={"status": "Rodando", "name": ["!=", self.name]}, pluck="name"):
			deles = set(frappe.get_all(ab.VARIANTE, filters={"parent": outro, "parenttype": ab.TESTE}, pluck="pagina"))
			if minhas & deles:
				problemas.append(_("Uma das páginas já está no teste {0}, que está rodando.").format(outro))
		original = paginas.get("a")
		if original:
			for chave, p in paginas.items():
				if chave == "a" or not p:
					continue
				if (p.head_html or "").strip() != (original.head_html or "").strip() or (
					(p.body_html or "").strip() != (original.body_html or "").strip()
				):
					avisos.append(
						_("{0}: os scripts do cabeçalho ou do rodapé diferem da original. Confira pixel e rastreamento.").format(
							chave.upper()
						)
					)
		return problemas, avisos

	# ------------------------------------------------------------ ações

	def _mudar(self, novo: str, **campos) -> dict:
		self.check_permission("write")
		self.status = novo
		self.update(campos)
		self.flags.mm_transicao = True
		self.save()
		return {"status": self.status}

	@frappe.whitelist()
	def iniciar(self) -> dict:
		if self.status not in ("Rascunho", "Pausado"):
			frappe.throw(_("Só inicia um teste em rascunho ou pausado."))
		problemas, avisos = self.conferir()
		if problemas:
			frappe.throw("<br>".join(problemas), title=_("O teste não pode começar"))
		saida = self._mudar("Rodando", iniciado_em=self.iniciado_em or now_datetime())
		for aviso in avisos:
			frappe.msgprint(aviso, indicator="orange")
		saida["avisos"] = avisos
		return saida

	@frappe.whitelist()
	def pausar(self) -> dict:
		if self.status != "Rodando":
			frappe.throw(_("Só pausa um teste rodando."))
		return self._mudar("Pausado")

	@frappe.whitelist()
	def encerrar(self, vencedora: str) -> dict:
		if self.status not in ("Rodando", "Pausado"):
			frappe.throw(_("Só encerra um teste rodando ou pausado."))
		chaves = [v.chave for v in self.variantes]
		if vencedora not in chaves:
			frappe.throw(_("Escolha a vencedora entre {0}.").format(", ".join(c.upper() for c in chaves)))
		return self._mudar("Encerrado", vencedora=vencedora, encerrado_em=now_datetime())

	@frappe.whitelist()
	def limpar_cache(self) -> dict:
		"""Refaz o mapa. O POST run_doc_method que chama isto também dispara a purga do nginx."""
		self.check_permission("write")
		ab.limpar_mapa()
		return {"ok": 1}

	@frappe.whitelist()
	def resultado(self) -> dict:
		self.check_permission("read")
		return ab.resultado(self)


def _assinatura(doc) -> tuple:
	return doc.pagina_entrada, [(v.pagina, cint(v.peso)) for v in doc.variantes]
