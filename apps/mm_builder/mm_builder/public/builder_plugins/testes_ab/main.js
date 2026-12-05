// Testes A/B — plugin do Frappe Builder que vem com o app mm_builder.
// Módulo ES sem etapa de build. Usa h() porque o "vue" do editor não traz o compilador de
// template. Estilo por style inline: o CSS do editor só tem as classes que ele mesmo usa.
// Cores só pelas variáveis do frappe-ui (--ink-*, --surface-*, --outline-*): elas trocam no tema
// escuro. Toda tela começa em css.pagina, que define a cor do texto; nada herda o preto do navegador.
import { computed, defineComponent, h, onMounted, ref } from "vue";
import { dashboardItems, lucideIcon } from "builder";
import { Badge, Button, call } from "frappe-ui";

const DT = "MM Teste AB";
const API = "mm_builder.api";
const COR = { Rascunho: "gray", Rodando: "green", Pausado: "amber", Encerrado: "blue" };
const CONVERSAO = { checkout: "Clique no checkout", venda: "Venda (página de obrigado)", formulario: "Ficha enviada", cta: "Clique no botão (CTA)" };

const cinza = "var(--ink-gray-5, #7c7c7c)";
const borda = "1px solid var(--outline-gray-2, #e2e2e2)";
const css = {
	pagina: { padding: "24px 32px", overflow: "auto", height: "100%", fontSize: "14px", maxWidth: "1100px", color: "var(--ink-gray-9, #0f0f0f)" },
	topo: { display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: "12px", marginBottom: "16px" },
	titulo: { fontSize: "20px", fontWeight: 600, margin: 0 },
	apagado: { color: cinza, fontSize: "13px", marginTop: "4px" },
	tabela: { width: "100%", borderCollapse: "collapse", marginTop: "8px" },
	th: { textAlign: "left", fontWeight: 500, padding: "8px", borderBottom: borda, color: cinza, fontSize: "12px" },
	td: { padding: "10px 8px", borderBottom: "1px solid var(--outline-gray-1, #ededed)", verticalAlign: "middle" },
	caixa: { border: borda, borderRadius: "8px", padding: "16px", margin: "16px 0" },
	aviso: { background: "var(--surface-amber-1, #fff7e6)", borderRadius: "6px", padding: "8px 12px", margin: "8px 0" },
	erro: { background: "var(--surface-red-1, #fdecec)", borderRadius: "6px", padding: "8px 12px", margin: "8px 0" },
	leitura: { background: "var(--surface-gray-2, #f3f3f3)", borderRadius: "6px", padding: "10px 12px", margin: "12px 0", fontWeight: 500 },
	linha: { display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap", margin: "8px 0" },
	campo: { height: "30px", borderRadius: "6px", border: borda, background: "var(--surface-base, #fff)", color: "inherit", padding: "0 8px", fontSize: "14px", minWidth: "320px", maxWidth: "100%" },
	rotulo: { display: "block", fontSize: "12px", color: cinza, margin: "12px 0 4px" },
	link: { color: "var(--ink-blue-8, #0475d3)" },
};

const pct = (x) => (x == null ? "—" : (x * 100).toFixed(1).replace(".", ",") + "%");
const quando = (s) => (s ? new Date(String(s).replace(" ", "T")).toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" }) : "—");
const texto = (e) => {
	const m = e && e.messages;
	const t = Array.isArray(m) && m.length ? m.join(" ") : (e && e.message) || "Algo deu errado.";
	return String(t).replace(/<br\s*\/?>/gi, " · ").replace(/<[^>]+>/g, "");
};
// Iniciar, pausar e encerrar passam por run_doc_method: esse POST também limpa o cache do nginx.
const metodo = (dn, method, args) => call("run_doc_method", { dt: DT, dn, method, args: JSON.stringify(args || {}) });

const caixaSelect = (valor, opcoes, vazio, aoMudar) =>
	h("select", { style: css.campo, value: valor, onChange: (e) => aoMudar(e.target.value) }, [
		h("option", { value: "", selected: !valor }, vazio),
		...opcoes.map((o) => h("option", { value: o.value, selected: o.value === valor }, o.label)),
	]);

// ------------------------------------------------------------------ lista

const Lista = defineComponent({
	props: { navigate: Function },
	setup(props) {
		const testes = ref(null);
		const erro = ref("");
		onMounted(() =>
			call(`${API}.listar`)
				.then((r) => (testes.value = r))
				.catch((e) => (erro.value = texto(e))),
		);
		return () =>
			h("div", { style: css.pagina }, [
				h("div", { style: css.topo }, [
					h("div", [
						h("h1", { style: css.titulo }, "Testes A/B"),
						h("div", { style: css.apagado }, "Divide o tráfego de uma URL entre páginas do Builder, sem redirecionar."),
					]),
					h(Button, { variant: "solid", label: "Novo teste", iconLeft: lucideIcon("lucide-plus"), onClick: () => props.navigate(["novo"]) }),
				]),
				erro.value ? h("div", { style: css.erro }, erro.value) : null,
				testes.value === null
					? h("div", { style: css.apagado }, "Carregando…")
					: !testes.value.length
						? h("div", { style: css.apagado }, "Nenhum teste ainda. Clique em Novo teste.")
						: h("table", { style: css.tabela }, [
								h("thead", h("tr", ["Teste", "URL", "Status", "Visitantes", "Início"].map((t) => h("th", { style: css.th }, t)))),
								h(
									"tbody",
									testes.value.map((t) =>
										h("tr", { style: { cursor: "pointer" }, onClick: () => props.navigate([t.name]) }, [
											h("td", { style: css.td }, [h("div", { style: { fontWeight: 500 } }, t.titulo), h("div", { style: css.apagado }, t.name)]),
											h("td", { style: css.td }, "/" + (t.rota_entrada || "")),
											h("td", { style: css.td }, h(Badge, { label: t.status, theme: COR[t.status] || "gray" })),
											h("td", { style: css.td }, String(t.visitantes || 0)),
											h("td", { style: css.td }, quando(t.iniciado_em)),
										]),
									),
								),
							]),
			]);
	},
});

// ------------------------------------------------------------------ novo teste

const Novo = defineComponent({
	props: { navigate: Function },
	setup(props) {
		const paginas = ref([]);
		const pastas = ref([]);
		const erro = ref("");
		const salvando = ref(false);
		const titulo = ref("");
		const pasta = ref("");
		const original = ref("");
		const variantes = ref([""]);
		const conversao = ref("checkout");
		const produto = ref("");
		const obrigado = ref("");

		onMounted(async () => {
			try {
				const [p, f] = await Promise.all([
					call("frappe.client.get_list", {
						doctype: "Builder Page",
						fields: ["name", "page_title", "route", "project_folder", "published", "staging"],
						filters: [["dynamic_route", "=", 0]],
						order_by: "modified desc",
						limit_page_length: 2000,
					}),
					call("frappe.client.get_list", { doctype: "Builder Project Folder", fields: ["name"], order_by: "name asc", limit_page_length: 500 }),
				]);
				paginas.value = p;
				pastas.value = f.map((x) => x.name);
			} catch (e) {
				erro.value = texto(e);
			}
		});

		const daPasta = computed(() => paginas.value.filter((p) => !pasta.value || p.project_folder === pasta.value));
		const opcoes = (fora) =>
			daPasta.value
				.filter((p) => !fora.includes(p.name))
				.map((p) => ({
					value: p.name,
					label: `${p.page_title || p.name} — /${p.route}${p.published ? "" : p.staging ? " (staging)" : " (não publicada)"}`,
				}));

		async function salvar() {
			erro.value = "";
			const escolhidas = variantes.value.filter(Boolean);
			if (!titulo.value.trim()) return (erro.value = "Dê um nome ao teste.");
			if (!original.value) return (erro.value = "Escolha a página original (A).");
			if (!escolhidas.length) return (erro.value = "Escolha pelo menos uma variante.");
			if (new Set([original.value, ...escolhidas]).size !== escolhidas.length + 1) return (erro.value = "Cada página só pode aparecer uma vez.");
			salvando.value = true;
			try {
				const doc = await call("frappe.client.insert", {
					doc: {
						doctype: DT,
						titulo: titulo.value.trim(),
						pagina_entrada: original.value,
						conversao: conversao.value,
						produto_eduzz: produto.value.trim(),
						pagina_obrigado: obrigado.value || null,
						variantes: [original.value, ...escolhidas].map((pagina) => ({ pagina, peso: 50 })),
					},
				});
				props.navigate([doc.name], { replace: true });
			} catch (e) {
				erro.value = texto(e);
			} finally {
				salvando.value = false;
			}
		}

		return () =>
			h("div", { style: css.pagina }, [
				h(Button, { variant: "ghost", label: "← Testes A/B", onClick: () => props.navigate([]) }),
				h("h1", { style: { ...css.titulo, marginTop: "12px" } }, "Novo teste A/B"),
				h("div", { style: css.apagado }, "A URL da página original passa a dividir os visitantes entre ela e as variantes, em partes iguais."),
				h("label", { style: css.rotulo }, "Nome do teste"),
				h("input", { style: css.campo, value: titulo.value, placeholder: "Ex.: Minicurso — abordagem Kanban", onInput: (e) => (titulo.value = e.target.value) }),
				h("label", { style: css.rotulo }, "Pasta (filtra as páginas)"),
				caixaSelect(pasta.value, pastas.value.map((p) => ({ value: p, label: p })), "Todas as pastas", (v) => (pasta.value = v)),
				h("label", { style: css.rotulo }, "Página original (A) — a URL dela é a que recebe o tráfego"),
				caixaSelect(original.value, opcoes(variantes.value), "Escolha a página", (v) => (original.value = v)),
				...variantes.value.map((v, i) => [
					h("label", { style: css.rotulo }, `Variante ${String.fromCharCode(66 + i)}`),
					h("div", { style: css.linha }, [
						caixaSelect(v, opcoes([original.value, ...variantes.value.filter((_, j) => j !== i)]), "Escolha a página", (novo) => {
							const lista = [...variantes.value];
							lista[i] = novo;
							variantes.value = lista;
						}),
						variantes.value.length > 1
							? h(Button, { variant: "ghost", label: "Remover", onClick: () => (variantes.value = variantes.value.filter((_, j) => j !== i)) })
							: null,
					]),
				]).flat(),
				h("div", { style: css.linha }, [
					h(Button, { variant: "subtle", label: "Adicionar variante", iconLeft: lucideIcon("lucide-plus"), onClick: () => (variantes.value = [...variantes.value, ""]) }),
				]),
				h("label", { style: css.rotulo }, "O que conta como conversão"),
				caixaSelect(conversao.value, Object.entries(CONVERSAO).map(([value, label]) => ({ value, label })), "Escolha", (v) => (conversao.value = v || "checkout")),
				h("label", { style: css.rotulo }, "Página de obrigado — para onde o checkout manda depois da compra; conta a venda, qualquer produto e gateway"),
				caixaSelect(
					obrigado.value,
					paginas.value
						.filter((p) => p.name !== original.value && !variantes.value.includes(p.name))
						.map((p) => ({ value: p.name, label: `${p.page_title || p.name} — /${p.route}${p.published ? "" : p.staging ? " (staging)" : " (não publicada)"}` })),
					"Sem página de obrigado",
					(v) => (obrigado.value = v),
				),
				h("label", { style: css.rotulo }, "Produto na Eduzz (opcional, só Eduzz) — confere as vendas pelo token e desfaz reembolsos"),
				h("input", { style: css.campo, value: produto.value, placeholder: "Ex.: 3164173", onInput: (e) => (produto.value = e.target.value) }),
				erro.value ? h("div", { style: css.erro }, erro.value) : null,
				h("div", { style: { ...css.linha, marginTop: "20px" } }, [
					h(Button, { variant: "solid", label: "Criar teste", loading: salvando.value, onClick: salvar }),
					h("span", { style: css.apagado }, "O teste nasce em rascunho. Você inicia na tela seguinte."),
				]),
			]);
	},
});

// ------------------------------------------------------------------ detalhe

function leitura(r) {
	if (!r || !r.variantes || !r.variantes.length) return "";
	if (!r.total_visitantes) return "Ainda sem visitas.";
	if (r.srm_alerta) return "A divisão de visitantes está desequilibrada. Confira antes de confiar no resultado.";
	const outras = r.variantes.slice(1);
	const cedo = r.cedo_demais ? " Ainda é cedo: cada variante precisa de 100 visitantes e 10 conversões." : "";
	const clara = outras.filter((v) => v.p_valor != null && v.p_valor < 0.05 && v.uplift != null).sort((x, y) => y.taxa - x.taxa)[0];
	if (clara && !r.cedo_demais) {
		return `${clara.chave.toUpperCase()} converte ${pct(Math.abs(clara.uplift))} ${clara.uplift >= 0 ? "a mais" : "a menos"} que A, com 95% de confiança.`;
	}
	return "Sem diferença clara entre as variantes até agora." + cedo;
}

const Detalhe = defineComponent({
	props: { nome: String, navigate: Function },
	setup(props) {
		const doc = ref(null);
		const res = ref(null);
		const erro = ref("");
		const avisos = ref([]);
		const ocupado = ref("");
		const encerrando = ref(false);
		const vencedora = ref("");

		async function carregar() {
			try {
				const [d, r] = await Promise.all([call("frappe.client.get", { doctype: DT, name: props.nome }), call(`${API}.resultado`, { teste: props.nome })]);
				doc.value = d;
				res.value = r;
			} catch (e) {
				erro.value = texto(e);
			}
		}
		async function acao(nome, args) {
			erro.value = "";
			ocupado.value = nome;
			try {
				const r = await metodo(props.nome, nome, args);
				avisos.value = (r && r.avisos) || [];
				encerrando.value = false;
				await carregar();
			} catch (e) {
				erro.value = texto(e);
			} finally {
				ocupado.value = "";
			}
		}
		onMounted(carregar);

		const botao = (rotulo, nome, extra) =>
			h(Button, { label: rotulo, loading: ocupado.value === nome, disabled: !!ocupado.value, onClick: () => acao(nome), ...(extra || {}) });

		return () => {
			const d = doc.value;
			const r = res.value;
			if (!d) {
				return h("div", { style: css.pagina }, [
					h(Button, { variant: "ghost", label: "← Testes A/B", onClick: () => props.navigate([]) }),
					erro.value ? h("div", { style: css.erro }, erro.value) : h("div", { style: css.apagado }, "Carregando…"),
				]);
			}
			const url = `${location.origin}/${d.rota_entrada || ""}`;
			const acoes = [];
			if (d.status === "Rascunho") acoes.push(botao("Iniciar", "iniciar", { variant: "solid" }));
			if (d.status === "Pausado") acoes.push(botao("Retomar", "iniciar", { variant: "solid" }));
			if (d.status === "Rodando") acoes.push(botao("Pausar", "pausar"));
			if (d.status === "Rodando" || d.status === "Pausado") {
				acoes.push(h(Button, { label: "Encerrar", disabled: !!ocupado.value, onClick: () => (encerrando.value = !encerrando.value) }));
			}
			acoes.push(h(Button, { variant: "ghost", label: "Atualizar números", onClick: carregar }));
			if (d.status !== "Rascunho") acoes.push(botao("Limpar cache", "limpar_cache", { variant: "ghost" }));

			return h("div", { style: css.pagina }, [
				h(Button, { variant: "ghost", label: "← Testes A/B", onClick: () => props.navigate([]) }),
				h("div", { style: { ...css.topo, marginTop: "12px" } }, [
					h("div", [
						h("div", { style: css.linha }, [h("h1", { style: css.titulo }, d.titulo), h(Badge, { label: d.status, theme: COR[d.status] || "gray" })]),
						h("div", { style: css.apagado }, [
							h("a", { href: url, target: "_blank", rel: "noopener", style: css.link }, url),
							` · ${CONVERSAO[d.conversao] || d.conversao} · início ${quando(d.iniciado_em)}`,
							d.pagina_obrigado ? ` · obrigado: ${d.pagina_obrigado}` : "",
							d.vencedora ? ` · vencedora ${d.vencedora.toUpperCase()}` : "",
						]),
					]),
					h("div", { style: css.linha }, acoes),
				]),
				encerrando.value
					? h("div", { style: css.caixa }, [
							h("div", { style: { fontWeight: 500 } }, "Qual variante venceu?"),
							h("div", { style: css.apagado }, d.servir_vencedora ? "Depois de encerrar, a URL passa a mostrar só a vencedora." : "Depois de encerrar, a URL volta a mostrar a original."),
							h("div", { style: css.linha }, [
								caixaSelect(vencedora.value, (d.variantes || []).map((v) => ({ value: v.chave, label: `${v.chave.toUpperCase()} — /${v.rota}` })), "Escolha", (v) => (vencedora.value = v)),
								h(Button, { variant: "solid", theme: "red", label: "Encerrar teste", disabled: !vencedora.value || !!ocupado.value, loading: ocupado.value === "encerrar", onClick: () => acao("encerrar", { vencedora: vencedora.value }) }),
							]),
						])
					: null,
				...avisos.value.map((a) => h("div", { style: css.aviso }, texto({ message: a }))),
				erro.value ? h("div", { style: css.erro }, erro.value) : null,
				r ? h("div", { style: css.leitura }, leitura(r)) : null,
				r
					? h("table", { style: css.tabela }, [
							h("thead", h("tr", ["Variante", "Página", "Visitantes", "Checkout", "Vendas", `Conversões (${CONVERSAO[r.meta] || r.meta})`, "Taxa", "Intervalo 95%", "vs A", "p-valor"].map((t) => h("th", { style: css.th }, t)))),
							h(
								"tbody",
								r.variantes.map((v) =>
									h("tr", [
										h("td", { style: { ...css.td, fontWeight: 600 } }, v.chave === "a" ? "A (original)" : v.chave.toUpperCase()),
										h("td", { style: css.td }, h("a", { href: `${location.origin}/${v.rota}`, target: "_blank", rel: "noopener", style: css.link }, "/" + v.rota)),
										h("td", { style: css.td }, String(v.visitantes)),
										h("td", { style: css.td }, String(v.checkout || 0)),
										h("td", { style: css.td }, String(v.venda || 0)),
										h("td", { style: css.td }, String(v.conversoes)),
										h("td", { style: css.td }, pct(v.taxa)),
										h("td", { style: css.td }, `${pct(v.ic[0])} – ${pct(v.ic[1])}`),
										h("td", { style: css.td }, v.uplift == null ? "—" : (v.uplift > 0 ? "+" : "") + pct(v.uplift)),
										h("td", { style: css.td }, v.p_valor == null ? "—" : v.p_valor.toFixed(3).replace(".", ",")),
									]),
								),
							),
						])
					: null,
				r && r.srm_p != null ? h("div", { style: css.apagado }, `Divisão de visitantes: p = ${r.srm_p.toFixed(3).replace(".", ",")} (abaixo de 0,001 indica problema).`) : null,
				h("div", { style: { ...css.apagado, marginTop: "16px" } }, [
					"Cada visitante conta uma vez e vê sempre a mesma variante. Robôs e quem está logado no editor não contam. A venda conta quando o comprador chega à página de obrigado do teste. ",
					"Para conferir uma variante sem contar, abra a URL com ?mm_ab=b. ",
					"Se a URL não mostrar o teste logo depois de iniciar, use Limpar cache. ",
					h("a", { href: `/app/mm-teste-ab/${encodeURIComponent(d.name)}`, target: "_blank", rel: "noopener", style: css.link }, "Abrir no Desk"),
				]),
			]);
		};
	},
});

// ------------------------------------------------------------------ rotas

const STATUS_PAGINA = (p) => (p.published ? ["Publicada", "green"] : p.staging ? ["Staging", "blue"] : ["Rascunho", "gray"]);

const Rotas = defineComponent({
	props: { navigate: Function },
	setup() {
		const paginas = ref(null);
		const testes = ref({});
		const erro = ref("");
		const busca = ref("");
		const fechados = ref(new Set());
		onMounted(async () => {
			try {
				const [p, t] = await Promise.all([
					call("frappe.client.get_list", {
						doctype: "Builder Page",
						fields: ["name", "page_title", "route", "published", "staging", "project_folder", "dynamic_route"],
						order_by: "route asc",
						limit_page_length: 5000,
					}),
					call(`${API}.paginas_em_teste`).catch(() => ({})),
				]);
				paginas.value = p;
				testes.value = t || {};
			} catch (e) {
				erro.value = texto(e);
			}
		});
		const grupos = computed(() => {
			const termo = busca.value.trim().toLowerCase();
			const mapa = new Map();
			for (const p of paginas.value || []) {
				const rota = (p.route || "").replace(/^\/+/, "");
				if (termo && !`${rota} ${p.page_title || ""} ${p.project_folder || ""}`.toLowerCase().includes(termo)) continue;
				const prefixo = rota.includes("/") ? rota.split("/")[0] : "(raiz)";
				if (!mapa.has(prefixo)) mapa.set(prefixo, []);
				mapa.get(prefixo).push({ ...p, rota });
			}
			return [...mapa.entries()].sort((a, b) => (a[0] === "(raiz)" ? 1 : b[0] === "(raiz)" ? -1 : a[0].localeCompare(b[0])));
		});
		const alterna = (g) => {
			const s = new Set(fechados.value);
			s.has(g) ? s.delete(g) : s.add(g);
			fechados.value = s;
		};
		const papel = (x) => (x[1] === "obrigado" ? "obrigado" : x[1] === "a" ? "A, original" : x[1].toUpperCase());
		return () =>
			h("div", { style: css.pagina }, [
				h("div", { style: css.topo }, [
					h("div", [
						h("h1", { style: css.titulo }, "Rotas"),
						h("div", { style: css.apagado }, "Páginas agrupadas pelo caminho da URL. Clique no grupo para abrir ou fechar."),
					]),
				]),
				h("input", { style: { ...css.campo, marginBottom: "12px" }, value: busca.value, placeholder: "Buscar rota, título ou pasta", onInput: (e) => (busca.value = e.target.value) }),
				erro.value ? h("div", { style: css.erro }, erro.value) : null,
				paginas.value === null
					? h("div", { style: css.apagado }, "Carregando…")
					: !grupos.value.length
						? h("div", { style: css.apagado }, "Nenhuma página encontrada.")
						: grupos.value.map(([grupo, lista]) =>
								h("div", { style: { marginBottom: "12px" } }, [
									h(
										"div",
										{ style: { cursor: "pointer", fontWeight: 600, padding: "6px 0", borderBottom: borda }, onClick: () => alterna(grupo) },
										`${fechados.value.has(grupo) ? "▸" : "▾"} ${grupo === "(raiz)" ? "(raiz)" : "/" + grupo + "/"}  ·  ${lista.length}`,
									),
									fechados.value.has(grupo)
										? null
										: h(
												"table",
												{ style: { ...css.tabela, tableLayout: "fixed" } },
												h(
													"tbody",
													lista.map((p) => {
														const [rotulo, cor] = STATUS_PAGINA(p);
														const ab = testes.value[p.name] || [];
														return h("tr", [
															h("td", { style: { ...css.td, width: "30%", wordBreak: "break-all" } }, [
																p.published || p.staging
																	? h("a", { href: `${location.origin}/${p.rota}`, target: "_blank", rel: "noopener", style: css.link }, "/" + p.rota)
																	: h("span", "/" + p.rota),
																p.dynamic_route ? h("span", { style: css.apagado }, "  (rota dinâmica)") : null,
															]),
															h("td", { style: { ...css.td, width: "22%" } }, p.page_title || p.name),
															h("td", { style: { ...css.td, width: "10%" } }, h(Badge, { label: rotulo, theme: cor })),
															h("td", { style: { ...css.td, width: "10%", color: cinza } }, p.project_folder || "—"),
															h(
																"td",
																{ style: { ...css.td, width: "20%" } },
																ab.map((x) =>
																	h("a", { href: `/builder/dashboard/testes-ab/${encodeURIComponent(x[0])}`, style: { display: "inline-block", margin: "2px 6px 2px 0" } }, h(Badge, { label: `${x[0]} · ${papel(x)}`, theme: x[2] === "Rodando" ? "green" : "amber" })),
																),
															),
															h("td", { style: { ...css.td, width: "8%", textAlign: "right" } }, h("a", { href: `/builder/page/${encodeURIComponent(p.name)}`, style: css.link }, "Editar")),
														]);
													}),
												),
											),
								]),
							),
			]);
	},
});

// ------------------------------------------------------------------ registro

const Painel = defineComponent({
	props: { path: { type: Array, default: () => [] }, navigate: Function },
	setup(props) {
		return () => {
			const primeiro = props.path[0];
			if (primeiro === "novo") return h(Novo, { navigate: props.navigate, key: "novo" });
			if (primeiro) return h(Detalhe, { nome: primeiro, navigate: props.navigate, key: primeiro });
			return h(Lista, { navigate: props.navigate, key: "lista" });
		};
	},
});

export default {
	install() {
		dashboardItems.register({ name: "testes-ab", label: "Testes A/B", icon: lucideIcon("lucide-split"), component: Painel });
		dashboardItems.register({ name: "rotas", label: "Rotas", icon: lucideIcon("lucide-route"), component: Rotas });
	},
};
