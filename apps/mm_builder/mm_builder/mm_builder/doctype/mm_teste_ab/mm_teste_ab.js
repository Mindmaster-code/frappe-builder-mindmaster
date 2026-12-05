// Botões do teste A/B no Desk. Cada ação é um método do documento (run_doc_method),
// e esse POST também limpa o micro-cache do nginx (mm-builder-cache-purga).
frappe.ui.form.on("MM Teste AB", {
	refresh(frm) {
		if (frm.is_new()) return;
		const status = frm.doc.status;
		const chamar = (metodo, args) => frm.call(metodo, args || {}).then(() => frm.reload_doc());

		if (status === "Rascunho" || status === "Pausado") {
			const rotulo = status === "Rascunho" ? __("Iniciar") : __("Retomar");
			frm.add_custom_button(rotulo, () => chamar("iniciar")).addClass("btn-primary");
		}
		if (status === "Rodando") {
			frm.add_custom_button(__("Pausar"), () => chamar("pausar"));
		}
		if (status === "Rodando" || status === "Pausado") {
			frm.add_custom_button(__("Encerrar"), () => {
				const opcoes = (frm.doc.variantes || []).map((v) => v.chave).join("\n");
				frappe.prompt(
					[{ fieldname: "vencedora", fieldtype: "Select", label: __("Vencedora"), options: opcoes, reqd: 1 }],
					(v) => chamar("encerrar", { vencedora: v.vencedora }),
					__("Encerrar teste"),
					__("Encerrar"),
				);
			});
		}
		frm.add_custom_button(__("Resultado"), () => frm.call("resultado").then((r) => mostrar(r.message)));
	},
});

function pct(x) {
	return x == null ? "—" : (x * 100).toFixed(1) + "%";
}

function mostrar(r) {
	const esc = frappe.utils.escape_html;
	const linhas = r.variantes
		.map(
			(v) => `<tr>
				<td><b>${v.chave.toUpperCase()}</b> ${esc(v.rota || v.pagina)}</td>
				<td>${v.visitantes}</td><td>${v.conversoes}</td><td>${pct(v.taxa)}</td>
				<td>${pct(v.ic[0])} – ${pct(v.ic[1])}</td>
				<td>${v.uplift == null ? "—" : (v.uplift > 0 ? "+" : "") + pct(v.uplift)}</td>
				<td>${v.p_valor == null ? "—" : v.p_valor.toFixed(3)}</td>
			</tr>`,
		)
		.join("");
	const avisos = [];
	if (r.cedo_demais) avisos.push(__("Cedo demais: cada variante precisa de 100 visitantes e 10 conversões."));
	if (r.srm_alerta) avisos.push(__("Divisão desequilibrada (SRM): confira a divisão antes de confiar no resultado."));
	frappe.msgprint({
		title: __("Resultado de {0}", [esc(r.titulo || r.teste)]),
		wide: true,
		message: `<table class="table table-bordered">
			<thead><tr><th>Variante</th><th>Visitantes</th><th>Conversões (${esc(r.meta)})</th><th>Taxa</th>
			<th>Intervalo 95%</th><th>vs A</th><th>p</th></tr></thead>
			<tbody>${linhas}</tbody></table>
			${avisos.map((a) => `<p class="text-warning">${a}</p>`).join("")}`,
	});
}
