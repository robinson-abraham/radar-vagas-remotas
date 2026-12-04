# Radar de Vagas Remotas em Redes e Infraestrutura

## 1. Sobre o projeto e problema resolvido

Quem procura vagas remotas de TI precisa conferir anúncios regularmente, identificar as oportunidades que aceitam candidaturas do Brasil e lembrar quais já viu. O Radar automatiza essa triagem e envia um resumo diário para um canal privado do Discord. O foco inicial é redes, infraestrutura, DevOps e suporte de TI.

O resumo traz até cinco vagas inéditas por execução, ordenadas da mais recente para a mais antiga. A quantidade encontrada depende dos anúncios disponíveis e dos filtros configurados.

## 2. Arquitetura e fluxo de funcionamento

```mermaid
flowchart LR
    A[Agendamento diário] --> B[Script Python]
    B -->|GET HTTPS| C[API pública do Remotive]
    C -->|JSON| D[Validação e filtro por cargo e região]
    D --> E[Consulta de IDs enviados em SQLite]
    E -->|Há vagas inéditas| F[Webhook do Discord]
    F -->|Mensagem confirmada| G[Registro dos IDs em SQLite]
```

O script valida a estrutura dos anúncios, descarta itens incompletos e busca as palavras-chave no título. A região é avaliada usando o campo indicado pelo Remotive para restrições geográficas. A primeira versão reconhece rótulos explícitos como Brasil, América Latina e `Worldwide`. Uma vaga com localização ambígua é descartada pelo filtro atual.

O Remotive é consultado novamente, com espera curta, em caso de timeout, HTTP 429 ou erro 5xx. Falhas de envio são registradas sem expor o token do Discord. O banco grava os IDs somente depois da confirmação do webhook e impede que duas execuções locais enviem o mesmo conjunto em paralelo. Se uma publicação for aceita e a confirmação se perder pela rede, o anúncio pode aparecer de novo em uma execução futura.

## 3. Tecnologias e APIs utilizadas

- **Python 3.10+** e biblioteca padrão para HTTPS, processamento de JSON, logs e banco SQLite.
- **Remotive** como fonte de vagas. O serviço publica os anúncios da API pública com 24 horas de atraso. O resumo mantém o nome da fonte e o link de cada anúncio. [API pública do Remotive](https://remotive.com/remote-jobs/api)
- **Discord** como destino através de um webhook do canal. A URL inclui um token e deve ser mantida como credencial privada. [Webhook do Discord](https://docs.discord.com/developers/resources/webhook#execute-webhook)
- **Agendador de Tarefas do Windows** ou **cron** no Linux para o disparo diário.

## 4. Pré-requisitos e como executar

É preciso ter Python 3.10 ou superior, conexão à internet e acesso a um canal privado no Discord em que seja possível criar webhooks. Para experimentar os filtros, basta ter Python.

```powershell
git clone https://github.com/robinson-abraham/radar-vagas-remotas.git
cd radar-vagas-remotas
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

No Discord, abre as configurações do canal, entra em **Integrações → Webhooks**, cria um webhook e copia a URL para `DISCORD_WEBHOOK_URL` no `.env`. Para mudar o perfil pesquisado, ajusta `JOB_KEYWORDS` com os termos separados por vírgula. `MAX_JOBS` aceita de 1 a 5. O Git ignora o `.env`, o banco e os logs.

```powershell
# Ver os resultados da API no terminal
python radar.py --preview

# Enviar o resumo real e gravar o log
python radar.py --log-file data/radar.log

# Agendar o envio diário; ajuste o horário conforme tua rotina
powershell -NoProfile -ExecutionPolicy Bypass -File .\agendar-windows.ps1 -Horario 08:00
```

A tarefa do Windows usa a sessão do usuário que a instalou e executa quando esse usuário está conectado. No Linux, copia `.env.example` com `cp .env.example .env` e inclui a seguinte linha no `crontab -e`, trocando o caminho pelo da instalação.

```cron
0 8 * * * /usr/bin/python3 /caminho/radar-vagas-remotas/radar.py --log-file /caminho/radar-vagas-remotas/data/radar.log
```

O banco `data/sent.sqlite3` mantém o histórico local e `data/radar.log` registra os resultados da execução agendada. Em caso de falha, consulta o log antes de repetir o envio.

## 5. Demonstração e resultados

O exemplo abaixo roda localmente com quatro anúncios fictícios. Dois passam pelos filtros iniciais.

```powershell
python radar.py --preview --input demo/vagas-exemplo.json
python -m unittest -v
```

**Consulta real ao Remotive em modo de prévia**

![Captura da saída real do radar, mostrando a quantidade de vagas lidas e um resultado compatível](demo/resultado.png)

Em 4 de dezembro de 2026, o script processou 16 vagas válidas e enviou uma ao Discord. Ao processar novamente o mesmo lote, registrou que não havia vagas inéditas.

![Log de execução real confirmando a entrega de uma vaga ao Discord](demo/envio-confirmado.png)

**Roteiro de apresentação (5 min)**

1. **Problema (1 min).** Mostra quanto trabalho manual dá consultar anúncios e conferir quais aceitam candidaturas do Brasil. Explica o recorte por área e região.
2. **Arquitetura (1 min).** Abre o GitHub e segue o fluxo do diagrama. O Remotive fornece o JSON, o Python aplica os filtros, o SQLite guarda o histórico e o Discord recebe o resumo.
3. **Demonstração ao vivo (2 min).** Dispara o envio com um histórico reservado para a apresentação. Abre a mensagem no canal e mostra o link original. Repete com o mesmo lote para demonstrar a deduplicação. Para esta parte, basta uma vaga elegível no lote ou um limite de envio que cubra todas as vagas elegíveis da amostra.
4. **Perguntas (1 min).** Prepara-te para mostrar onde mudar uma palavra-chave, explicar quando um ID é salvo no SQLite e indicar onde ficam a credencial do webhook e os logs.

Para a demonstração, podes guardar uma resposta real de antemão com `New-Item -ItemType Directory -Force data` seguido de `curl.exe -fsS https://remotive.com/api/remote-jobs -o data/remotive-demo.json`. Usa `python radar.py --input data/remotive-demo.json --state data/demo.sqlite3` para repetir a demonstração com o mesmo lote. A prévia com o mesmo arquivo mostra quantas vagas passam pelo filtro. O arquivo fictício do repositório funciona apenas em modo de prévia.

## 6. Melhorias futuras

- Adicionar filtros configuráveis para senioridade e outros países de residência.
- Integrar outra fonte oficial de vagas e identificar anúncios repetidos entre plataformas.
- Mostrar contagens semanais por área e por região para ajustar os filtros com base nos resultados.
