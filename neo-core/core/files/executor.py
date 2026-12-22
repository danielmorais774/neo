"""Module executor das tools file_* (docs/file-store-plan.md §4).

Camada fina: traduz a tool call para o FileStore e devolve texto/estrutura
compacta pensada para o modelo relatar. Erros de negócio (FileStoreError) viram
mensagem clara em vez de stack — o modelo precisa entender e corrigir o rumo
(ler por fatia, materializar no sandbox, avisar o usuário sobre a quota).

Contexto (user/session) é injetado por request via ``set_context`` — o mesmo
padrão de devices/finance, porque ``file_save``/``file_list`` são por usuário.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from PIL import Image, ImageOps

from core.authority import current_authority
from core.composition.publication import owned_delivery
from core.files.store import FileStore, FileStoreError
from core.memory.leituras_indice import Leitura, registrar
from shared.ajustes import VisaoDeArquivos, ajustes

logger = logging.getLogger(__name__)


_OLHAR_FORMATOS = ("PNG", "JPEG", "WEBP")


def _prepara_imagem(path: Path, limites: VisaoDeArquivos) -> str:
    """Valida o original e só redimensiona se ultrapassar o teto de envio."""
    with path.open("rb") as arquivo:
        dados = arquivo.read(limites.origem_max_bytes + 1)
    if len(dados) > limites.origem_max_bytes:
        raise FileStoreError("too_large", "A imagem ultrapassa o limite de leitura do original.")

    try:
        with Image.open(io.BytesIO(dados), formats=_OLHAR_FORMATOS) as imagem:
            if imagem.width * imagem.height > limites.origem_max_pixels:
                raise FileStoreError("too_large", "A imagem ultrapassa o limite de pixels.")
            if getattr(imagem, "is_animated", False):
                raise FileStoreError("bad_format", "Envie uma imagem estática.")
            imagem.load()
            mime = Image.MIME[imagem.format]
            if len(dados) > limites.envio_max_bytes:
                imagem = ImageOps.exif_transpose(imagem)
                imagem.thumbnail((limites.jpeg_lado_max, limites.jpeg_lado_max), Image.Resampling.LANCZOS)
                branco = Image.new("RGB", imagem.size, "white")
                rgba = imagem.convert("RGBA")
                branco.paste(rgba, mask=rgba.getchannel("A"))
                buffer = io.BytesIO()
                branco.save(buffer, "JPEG", quality=limites.jpeg_qualidade, optimize=True)
                dados = buffer.getvalue()
                mime = "image/jpeg"
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise FileStoreError("bad_format", "Não pude decodificar a imagem como PNG, JPEG ou WebP. Se for um documento, renderize a página antes.") from exc
    if len(dados) > limites.envio_max_bytes:
        raise FileStoreError("too_large", "A imagem reduzida ainda ultrapassa o limite de envio.")
    return f"data:{mime};base64,{base64.b64encode(dados).decode('ascii')}"


_OLHAR_SISTEMA = (
    "Você confere, para outro assistente que NÃO enxerga imagens, páginas de um documento "
    "(ou imagens) geradas antes de entregar ao usuário. Responda em português, em tópicos "
    "curtos: 1) o que está visível no topo (logo, cabeçalho, título); 2) cada campo de "
    "formulário e o valor que aparece — diga VAZIO quando não houver valor; 3) problemas: "
    "texto cortado ou sobreposto, formatação desigual entre blocos parecidos, imagem "
    "faltando, página em branco; 4) a resposta à pergunta. Transcreva valores exatamente "
    "como aparecem. Não invente o que não dá para ler: diga 'ilegível'."
)


class FilesExecutor:
    """Executor server-side das tools file_*."""

    def __init__(self, store: FileStore, llm: Any = None, *, db: Any = None) -> None:
        self._store = store
        self._db = db
        # Só o file_olhar usa: sem roteador de LLM, ele recusa com motivo.
        self._llm = llm
        self._user_id: UUID | None = None
        self._session_id: UUID | None = None

    def set_context(self, user_id: UUID | None = None, session_id: UUID | None = None) -> None:
        self._user_id = user_id
        self._session_id = session_id

    async def execute(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        try:
            return await self._dispatch(tool_name, arguments)
        except FileStoreError as exc:
            # Erro esperado (quota, formato, path): mensagem acionável, sem stack.
            return {"error": exc.code, "message": exc.message}

    async def _dispatch(self, tool_name: str, arguments: dict[str, Any]) -> Any:
        if tool_name == "file_olhar":
            return await self._olhar(arguments)
        if tool_name == "conferir_cupom":
            return self._conferir_cupom(arguments)
        if tool_name == "file_list":
            return await self._list(arguments)
        if tool_name == "file_info":
            return await self._info(arguments)
        if tool_name == "file_read":
            leitura = await self._store.read_slice(
                str(arguments.get("file_id") or ""),
                start_line=int(arguments.get("start_line") or 1),
                max_lines=int(arguments.get("max_lines") or 200),
            )
            await self._registrar_leituras(Leitura(
                "file_read", leitura["content"], f'{leitura["start_line"]}–{leitura["end_line"]}',
                arquivo_id=leitura["file_id"],
            ))
            return leitura
        if tool_name == "file_stage":
            varios = arguments.get("file_ids") or []
            if isinstance(varios, str):
                varios = varios.replace(",", " ").split()
            ids = list(dict.fromkeys(
                str(fid).strip() for fid in (arguments.get("file_id"), *varios) if str(fid or "").strip()
            ))
            target = str(arguments.get("target") or "workbench")
            if len(ids) > 1:
                return await self._store.stage_many(ids, target=target)
            return await self._store.stage(ids[0] if ids else "", target=target, name=arguments.get("name"))
        if tool_name == "file_save":
            entry = await self._store.harvest(
                str(arguments.get("path") or ""),
                name=arguments.get("name"),
                # Sempre `perm`: era o modelo que escolhia, e ele trocava de
                # turno para turno (session-a20f4722: o 2º dos 3 MP3 entregues
                # saiu `temp` sem ninguém pedir e sumiria em 7 dias). Arquivo que
                # o usuário quer descartar passa por `file_set_retention`.
                retention="perm",
                user_id=self._user_id,
                session_id=self._session_id,
            )
            igual = await self._arquivo_ja_no_catalogo(entry)
            if igual is not None:
                return {
                    "file_id": str(igual.id),
                    "name": igual.name,
                    "size_bytes": igual.size_bytes,
                    "retention": igual.retention,
                    "reaproveitado": True,
                    "message": (
                        f"'{igual.name}' já estava no catálogo com exatamente este conteúdo "
                        f"(id={igual.id}); não criei outra versão. Use este id. A interface já "
                        "mostra um botão de download pra este arquivo — só confirme em uma frase "
                        "curta, sem escrever link."
                    ),
                }
            return {
                "file_id": str(entry.id),
                "name": entry.name,
                "size_bytes": entry.size_bytes,
                "retention": entry.retention,
                "message": (
                    f"'{entry.name}' guardado no catálogo (id={entry.id}). A interface "
                    "já mostra um botão de download pra este arquivo automaticamente — "
                    "só confirme que salvou, em uma frase curta. Você NÃO tem uma URL "
                    "para citar: nunca escreva um link de download você mesmo."
                ),
            }
        if tool_name == "file_offer":
            # "Me mostra o botão de download" de algo que JÁ está no catálogo: sem
            # isto o único jeito era file_save de novo (outra linha, outro id) — e na
            # sessão f33632b4 a frase virou um plano de run_command que falhou inteiro.
            entry = await self._store.get(str(arguments.get("file_id") or ""))
            authority = current_authority()
            user_id = authority.user_id if authority else self._user_id
            if entry is None or entry.status != "available" or not owned_delivery(entry, user_id):
                return {
                    "error": "not_found",
                    "message": "esse file_id não está disponível no catálogo — confira no registro de arquivos da conversa.",
                }
            return {
                "file_id": str(entry.id),
                "name": entry.name,
                "size_bytes": entry.size_bytes,
                "offered": True,
                "message": (
                    f"O botão de download de '{entry.name}' vai junto da sua resposta. Diga em uma "
                    "frase que ele está aí; não escreva link nenhum."
                ),
            }
        if tool_name == "file_set_retention":
            entry = await self._store.set_retention(
                str(arguments.get("file_id") or ""),
                str(arguments.get("retention") or "perm"),
            )
            when = f" Expira em {entry.expires_at:%d/%m}." if entry.expires_at else " Não expira."
            return {
                "file_id": str(entry.id),
                "retention": entry.retention,
                "message": f"'{entry.name}' agora é {entry.retention}.{when}",
            }
        raise ValueError(f"Unknown files tool: {tool_name}")

    async def _arquivo_ja_no_catalogo(self, entry: Any) -> Any:
        """Se os bytes recém-publicados já existem nesta conversa, descarta a linha nova.

        Devolve a linha que já existia (promovida a `perm`, porque `file_save` sempre
        é permanente), ou ``None`` quando é arquivo novo. Qualquer falha devolve
        ``None``: publicar nunca pode falhar por causa disto.
        """
        if not ajustes().cerebro.file_save_reaproveita_igual:
            return None
        buscar = getattr(self._store, "find_equivalente", None)
        if buscar is None:
            return None
        try:
            igual = await buscar(entry)
            if igual is None:
                return None
            if igual.retention != "perm":
                igual = await self._store.set_retention(igual.id, "perm")
            await self._store.delete(entry.id)
            logger.info("[files] file_save reaproveitou %s (mesmos bytes de %s)", igual.id, entry.id)
            return igual
        except Exception as exc:  # noqa: BLE001
            logger.warning("[files] file_save: reaproveitamento falhou (%s); mantendo a linha nova", exc)
            return None

    async def _list(self, arguments: dict[str, Any]) -> dict[str, Any]:
        entries = await self._store.list_files(
            retention=arguments.get("retention"),
            origin=arguments.get("origin"),
            q=arguments.get("q"),
            limit=int(arguments.get("limit") or 50),
        )
        if not entries:
            return {"files": [], "note": "Nenhum arquivo no catálogo com esses filtros."}
        return {
            "files": [
                {
                    "file_id": str(e.id),
                    "name": e.name,
                    "mime": e.mime,
                    "size_bytes": e.size_bytes,
                    "retention": e.retention,
                    "origin": e.origin,
                    "created_at": e.created_at.isoformat(),
                }
                for e in entries
            ],
            "count": len(entries),
        }

    async def _info(self, arguments: dict[str, Any]) -> dict[str, Any]:
        entry = await self._store.get(str(arguments.get("file_id") or ""))
        if entry is None:
            return {"error": "not_found", "message": "arquivo não encontrado no catálogo."}
        meta = entry.meta_json or {}
        payload: dict[str, Any] = {
            "file_id": str(entry.id),
            "name": entry.name,
            "mime": entry.mime,
            "size_bytes": entry.size_bytes,
            "retention": entry.retention,
            "status": entry.status,
            "origin": entry.origin,
            "created_at": entry.created_at.isoformat(),
            "extraction": meta.get("extraction"),
        }
        for key in ("line_count", "pages", "preview_head"):
            if meta.get(key) is not None:
                payload[key] = meta[key]
        if entry.expires_at:
            payload["expires_at"] = entry.expires_at.isoformat()
        if entry.status != "available":
            payload["note"] = f"Arquivo está '{entry.status}' — não dá para ler nem materializar."
        elif meta.get("extraction") == "pending":
            payload["note"] = (
                "Binário sem extração de texto (chega na F2). Para trabalhar nele use "
                "file_stage e processe no sandbox com neo_bash."
            )
        return payload

    @staticmethod
    def _conferir_cupom(arguments: dict[str, Any]) -> Any:
        """As contas da nota transcrita, calculadas aqui (``core.files.contas``).

        session-3b19d27a: a visão leu "1 × 39,99 = 33,99" e o modelo, fazendo a
        conta de cabeça, concluiu o contrário do certo. Aqui a conta e a dedução
        de qual leitura errou saem prontas.
        """
        from core.files.contas import conferir, de_dicionarios

        itens, totais, problemas = de_dicionarios(
            arguments.get("itens"),
            {k: arguments.get(k) for k in (
                "valor_a_pagar", "qtde_itens", "pagamentos", "troco", "descontos", "acrescimos",
            )},
        )
        if not itens:
            return {
                "error": "bad_args",
                "message": "passe 'itens' com o 'total' de cada linha"
                + (f" ({'; '.join(problemas)})" if problemas else "") + ".",
            }
        v = conferir(itens, totais)
        saida: dict[str, Any] = {
            "ok": v.ok,
            "fecha": v.fecha,
            "todas_as_linhas_lidas": v.cobre,
            "soma_dos_itens": str(v.soma_itens),
            "conferencia": v.texto,
        }
        if v.correcoes:
            saida["correcoes"] = [
                {
                    "item": (c.item + 1) if c.item >= 0 else "valor_a_pagar",
                    "de": str(c.de), "para": str(c.para), "confianca": c.confianca,
                }
                for c in v.correcoes
            ]
        if problemas:
            saida["ignorados"] = problemas
        return saida

    async def _olhar(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Lê o lote por item e só confirma imagens cuja leitura voltou do modelo."""
        from shared.config import get_settings

        if self._llm is None:
            return {"error": "sem_visao", "message": "O core está sem roteador de visão."}

        caminhos = arguments.get("imagens") or []
        if isinstance(caminhos, str):
            caminhos = [caminhos]
        ids = arguments.get("file_ids") or []
        if isinstance(ids, str):
            ids = [ids]
        ids = [arguments.get("file_id"), *ids]
        fontes = list(dict.fromkeys(
            (campo, str(valor).strip())
            for campo, valores in (("file_id", ids), ("path", caminhos))
            for valor in valores if str(valor or "").strip()
        ))
        pergunta = str(arguments.get("pergunta") or "").strip()
        if not fontes or not pergunta:
            return {"error": "bad_args", "message": "Passe 'pergunta' e 'file_id', 'file_ids' ou 'imagens'."}

        limites = ajustes().visao_de_arquivos
        autoridade = current_authority()
        usuario = autoridade.user_id if autoridade is not None else self._user_id
        prontos: list[tuple[int, dict[str, str], str]] = []
        resultados: dict[int, dict[str, Any]] = {}
        for index, (campo, valor) in enumerate(fontes):
            item = {campo: valor}
            try:
                if index >= limites.imagens_por_chamada:
                    raise FileStoreError("too_many", "A imagem excede o limite por chamada.")
                if campo == "file_id":
                    entrada = await self._store.get(valor)
                    if (entrada is None or entrada.status != "available"
                            or (entrada.user_id is not None and str(entrada.user_id) != str(usuario))
                            or not owned_delivery(entrada, usuario)):
                        raise FileStoreError("not_found", "A imagem não está disponível no catálogo.")
                    item["name"] = entrada.name
                    path = self._store.blob_path(entrada.sha256)
                else:
                    path = self._store.resolve_workspace_path(valor)
                    item["name"] = path.name
                if not path.is_file():
                    raise FileStoreError("not_found", "O arquivo da imagem não está disponível.")
                imagem = await asyncio.to_thread(_prepara_imagem, path, limites)
                prontos.append((index, item, imagem))
            except FileStoreError as exc:
                resultados[index] = {**item, "error": exc.code, "motivo": exc.message}
            except OSError:
                resultados[index] = {**item, "error": "unreadable", "motivo": "Não pude abrir a imagem."}

        modelo = get_settings().browser_local_vision_model
        leituras = await asyncio.gather(*(
            self._descrever_imagem(modelo, pergunta, imagem, item)
            for _, item, imagem in prontos
        ))
        resultados.update((index, leitura) for (index, _, _), leitura in zip(prontos, leituras))
        itens = [resultados[i] for i in range(len(fontes))]
        arquivos = [item for item in itens if "o_que_se_ve" in item]
        falhas = [item for item in itens if "error" in item]
        await self._registrar_leituras(*(
            Leitura("file_olhar", item["o_que_se_ve"], arquivo_id=item["file_id"])
            for item in arquivos if "file_id" in item
        ))
        return {
            "ok": len(arquivos) == len(fontes),
            "modelo": modelo,
            "imagens": len(arquivos),
            "arquivos": arquivos,
            "falhas": falhas,
            "o_que_se_ve": "\n\n".join(f"{a['name']}: {a['o_que_se_ve']}" for a in arquivos),
            **({"error": falhas[0]["error"], "message": falhas[0]["motivo"]} if not arquivos else {}),
        }

    async def _registrar_leituras(self, *leituras: Leitura) -> None:
        autoridade = current_authority()
        dono = autoridade.user_id if autoridade is not None else self._user_id
        sessao = autoridade.session_id if autoridade is not None else self._session_id
        await registrar(self._db, dono, sessao, *leituras)

    async def _descrever_imagem(self, modelo: str, pergunta: str, imagem: str, item: dict[str, str]) -> dict[str, str]:
        from shared.types import Message, MessageRole

        try:
            provider = self._llm.get_provider_for_model(modelo)
            resposta = await provider.complete(
                messages=[
                    Message(role=MessageRole.SYSTEM, content=_OLHAR_SISTEMA),
                    Message(role=MessageRole.USER, content=pergunta, images=[imagem]),
                ],
                model=modelo,
                temperature=0.1,
                max_tokens=900,
                disable_thinking=True,
            )
            texto = (resposta.get_content() or "").strip()
        except Exception as exc:  # A indisponibilidade de uma leitura não invalida as outras.
            logger.warning("[files] visão falhou para um item: %s", type(exc).__name__)
            return {**item, "error": "visao_indisponivel", "motivo": "O modelo de visão falhou nesta imagem."}
        if not texto:
            return {**item, "error": "visao_vazia", "motivo": "O modelo de visão respondeu sem conteúdo."}
        return {**item, "o_que_se_ve": texto}
