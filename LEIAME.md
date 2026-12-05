# Frappe Builder — kit de servidor

Instala o Frappe Builder pronto para produção num servidor com Docker. O pacote traz:

- **Frappe e Builder nas tags oficiais** (versões em `versoes.env`), com 16 melhorias do editor
  (`patches/builder/SERIE`) e 1 do Frappe (`patches/frappe/SERIE`). O instalador confere que o
  código ficou idêntico ao testado: compara o hash da árvore depois dos patches com `ARVORE`.
- **Teste A/B nativo** (app `mm_builder`): divide uma URL entre 2 ou mais páginas do Builder, sem
  redirect. Mede visita, clique no checkout, formulário, CTA e venda. Item "Testes A/B e Rotas" na
  barra lateral do painel.
- **gunicorn** no lugar do servidor de desenvolvimento do bench.
- **nginx com micro-cache** na frente do Frappe, com limpeza quando alguém publica.

O kit não traz dados, páginas, chaves nem integrações de outra empresa.

## Requisitos

- Linux com Docker e o plugin `docker compose`; `curl`.
- 4 GB de memória (8 GB recomendados) e 12 GB livres no disco do Docker.
- Acesso à internet durante a instalação (GitHub, npm e PyPI).
- Um domínio com HTTPS para o site. O nginx do host é opcional, mas recomendado.

## Instalar

1. Descompacte numa pasta permanente, por exemplo `/opt/frappe-builder`. Os volumes do Docker
   ficam ligados ao nome do projeto, não à pasta, mas o `compose.yml` precisa continuar lá.
2. `cp env.exemplo .env` e preencha `SITE`, `MYSQL_ROOT_PASSWORD` e `ADMIN_PASSWORD`. Confira
   `FUSO_HORARIO`. Se esta máquina já roda outro Frappe com Docker, troque `COMPOSE_PROJECT_NAME`
   e as portas.
3. `./instalar.sh`. A primeira vez leva de 20 a 40 minutos.
4. Siga os 4 passos que o instalador mostra no fim: nginx, limpeza do cache, HTTPS e o aceite do
   plugin no painel.

O instalador recusa um `COMPOSE_PROJECT_NAME` que já tenha contêiner ou volume criado fora do
kit. Assim ele nunca reaproveita o banco de outra instalação.

## Teste A/B

No painel do Builder (`https://<site>/builder`), item **Testes A/B**:

1. **Novo teste**: escolha a página de entrada (a URL que recebe o tráfego) e as variantes. Toda
   variante precisa estar publicada.
2. **Conversão**: clique no checkout, envio de formulário, clique num CTA (seletor CSS) ou venda.
3. **Venda por qualquer gateway**: escolha a página de obrigado do Builder para onde o checkout
   manda depois da compra. O script dessa página registra a venda da variante que o visitante viu.
   O campo "Produto na Eduzz" só serve a quem cruza vendas pela API da Eduzz; sem isso, deixe vazio.
4. **Iniciar**. A URL de entrada passa a dividir o tráfego. Um cookie fixa a variante de cada
   visitante. Para ver uma variante: `?mm_ab=b` na URL.
5. **Resultado**: taxa por variante, intervalo de confiança, valor-p e alerta de divisão
   desequilibrada. **Encerrar** escolhendo a vencedora; o teste pode continuar servindo a vencedora
   na URL de entrada.

Item **Rotas**: todas as páginas agrupadas pelo primeiro trecho da rota, com status, pasta e
marcação de teste A/B.

## Operação

| Para | Comando, na pasta do kit |
| --- | --- |
| Ver o log | `docker compose logs -f frappe` |
| Parar e subir | `docker compose stop` e `docker compose up -d` |
| Conferir e subir o que parou | `./instalar.sh` (seguro de repetir) |
| Backup do site | `docker compose exec frappe bash -c 'cd frappe-bench && bench --site <site> backup --with-files'` |
| Abrir um shell no bench | `docker compose exec frappe bash` |
| Apagar tudo deste projeto e recomeçar | `docker compose down -v` (apaga banco e bench) |

O backup fica dentro do volume, em `frappe-bench/sites/<site>/private/backups`. Copie para fora
com `docker compose cp frappe:/home/frappe/frappe-bench/sites/<site>/private/backups ./backups`.

## Atualizar

O kit instala do zero. Para atualizar uma instalação existente, faça backup e use o kit da versão
nova, seguindo o LEIAME dela. Este kit não automatiza a migração entre versões.

## Segurança

- As portas do Docker ficam em `127.0.0.1`: só o nginx do host fala com o Frappe.
- O `.env` fica com permissão 600. Apague `ADMIN_PASSWORD` dele depois da instalação.
- O plugin de teste A/B começa desligado e pede aceite no painel, como todo plugin do Builder.
