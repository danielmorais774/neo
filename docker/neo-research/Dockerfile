# neo-research — GPT Researcher fixado atrás do contrato do Neo.
# docs/pesquisa-web-implementacao-plan.md §2.4 (F3). Roda SEM internet
# (research-net é internal): busca, leitura e LLM passam pelo neo-core.
#
# Atualizar o GPT Researcher = trocar a versão abaixo, rebuild, e rodar a régua
# curta da F3 antes e depois (docs/pesquisa-web-runbook.md, na F8).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken

# O uvicorn vem do próprio SDK (gpt-researcher 0.17.0 pede uvicorn>=0.34.2).
# O freeze registra as versões exatas que entraram nesta imagem.
RUN pip install "gpt-researcher==0.17.0" && pip freeze > /opt/neo-research.freeze

# O tiktoken baixa a codificação da internet no primeiro uso; aqui dentro não há
# internet. As duas que o SDK e o LangChain usam ficam na imagem.
RUN python -c "import tiktoken; [tiktoken.get_encoding(e) for e in ('o200k_base', 'cl100k_base')]"

COPY neo_retriever /opt/neo_retriever
RUN pip install /opt/neo_retriever \
    && python -c "from importlib.metadata import entry_points; assert [e for e in entry_points(group='gpt_researcher.retrievers') if e.name == 'neo']"

RUN useradd -m -u 1000 pesquisa && mkdir -p /data/pesquisas && chown -R pesquisa /data
USER pesquisa
WORKDIR /app

CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8090"]
