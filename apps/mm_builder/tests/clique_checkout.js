// Roda o script injetado (nucleo.script) num navegador de mentira e imprime, em JSON, o que ele
// mandou ao servidor em cada carga da página. Uso: node clique_checkout.js <script.html> <roteiro.json>
// roteiro: [[href clicado, ...] por carga]. Cargas seguidas dividem cookie e localStorage (recarga).
const vm = require("vm");
const fs = require("fs");

const html = fs.readFileSync(process.argv[2], "utf8");
const codigo = html.replace(/^<script[^>]*>/, "").replace(/<\/script>$/, "");
const roteiro = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const armazenamento = {};
const pote = { v: "" };

const cargas = roteiro.map((cliques) => {
	const enviados = [];
	const ouvintes = {};
	const documento = {
		prerendering: false,
		addEventListener(tipo, f) {
			(ouvintes[tipo] = ouvintes[tipo] || []).push(f);
		},
	};
	Object.defineProperty(documento, "cookie", {
		get: () => pote.v,
		set: (v) => {
			pote.v = String(v).split(";")[0];
		},
	});
	const contexto = vm.createContext({
		document: documento,
		location: new URL("https://paginas.exemplo/testes/ab-prova-a?utm_source=ig"),
		localStorage: {
			getItem: (k) => (k in armazenamento ? armazenamento[k] : null),
			setItem: (k, v) => {
				armazenamento[k] = String(v);
			},
		},
		navigator: {},
		fetch: (_url, opcoes) => {
			enviados.push(JSON.parse(opcoes.body));
			return Promise.resolve();
		},
		URL,
		URLSearchParams,
	});
	vm.runInContext(codigo, contexto);
	for (const href of cliques) {
		const el = {
			getAttribute: (n) => (n === "href" ? href : null),
			hasAttribute: () => false,
			matches: () => false,
			closest() {
				return this;
			},
		};
		for (const f of ouvintes.click || []) f({ type: "click", target: el, button: 0 });
	}
	return enviados;
});
process.stdout.write(JSON.stringify(cargas));
