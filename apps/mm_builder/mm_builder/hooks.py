app_name = "mm_builder"
app_title = "MM Builder"
app_publisher = "MindMaster"
app_description = "Teste A/B nativo no Frappe Builder"
app_license = "MIT"

required_apps = ["builder"]

export_python_type_annotations = True
require_type_annotated_api_methods = True

# Fica por último na lista de apps: o Frappe usa o retorno do último resolver.
# Fora de teste, resolver.resolve devolve o que o Builder devolveria.
website_path_resolver = "mm_builder.resolver.resolve"
after_request = ["mm_builder.resolver.after_request"]

doc_events = {
	"Builder Page": {
		"on_update": "mm_builder.resolver.pagina_mudou",
		"on_trash": "mm_builder.resolver.pagina_mudou",
	}
}

# Tela "Testes A/B" no painel do Builder (sistema de plugins do Builder 1.40+).
builder_plugins = ["testes_ab"]
