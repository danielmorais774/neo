"""User-Agent do Python que o Neo roda no sandbox (neo-workbench).

Carregado sozinho pelo Python porque o neo-core põe esta pasta no ``PYTHONPATH``
de todo comando do sandbox (``core/workbench/sandbox.py``). Sem ele, ``requests``,
``urllib`` e ``httpx`` saem com o UA da biblioteca (``python-requests/2.x``), e o
Wikimedia recusa com 403. Caso 89ff536d (02/12): o download da bandeira de
Portugal deu 403, o Neo desistiu e DESENHOU um brasão inventado. Com o UA
identificado, a mesma URL dá 200.

A regra é a do ``web_fetch`` (``modules/web_search/fetch.py::headers_for``): UA
identificado nos hosts cuja política pede, UA de navegador no resto. Só troca o UA
GENÉRICO da biblioteca: um que o script definiu fica como está.

Nada aqui pode derrubar o Python do sandbox: qualquer erro deixa tudo como estava.
"""

import os
import sys

_GENERICOS = ("python-requests/", "python-urllib/", "python-httpx/")


def _instalar() -> None:
    identificado = os.environ.get("NEO_UA_IDENTIFICADO", "")
    navegador = os.environ.get("NEO_UA_NAVEGADOR", "")
    if not identificado or not navegador:
        return
    sufixos = tuple(s for s in os.environ.get("NEO_UA_HOSTS_IDENTIFICADOS", "").split(",") if s)

    from urllib.parse import urlsplit

    def ua_para(url: str) -> str:
        try:
            host = (urlsplit(str(url)).hostname or "").lower().rstrip(".")
        except Exception:  # noqa: BLE001
            host = ""
        if any(host == s or host.endswith("." + s) for s in sufixos):
            return identificado
        return navegador

    def generico(valor) -> bool:
        if valor is None:
            return True
        if isinstance(valor, bytes):
            valor = valor.decode("latin-1", "ignore")
        return str(valor).lower().startswith(_GENERICOS)

    def em_requests(mod) -> None:
        original = mod.HTTPAdapter.send

        def send(self, request, *a, **k):
            try:
                if generico(request.headers.get("User-Agent")):
                    request.headers["User-Agent"] = ua_para(request.url)
            except Exception:  # noqa: BLE001
                pass
            return original(self, request, *a, **k)

        mod.HTTPAdapter.send = send

    def em_urllib(mod) -> None:
        original = mod.AbstractHTTPHandler.do_request_

        def do_request_(self, request):
            request = original(self, request)
            try:
                if generico(request.get_header("User-agent")):
                    ua = ua_para(request.full_url)
                    if "User-agent" in request.headers:
                        request.headers["User-agent"] = ua
                    else:
                        request.add_unredirected_header("User-agent", ua)
            except Exception:  # noqa: BLE001
                pass
            return request

        mod.AbstractHTTPHandler.do_request_ = do_request_
        # HTTPHandler/HTTPSHandler guardaram o do_request_ ORIGINAL como
        # http_request/https_request quando a classe foi criada: trocar só ele não basta.
        mod.HTTPHandler.http_request = do_request_
        if hasattr(mod, "HTTPSHandler"):
            mod.HTTPSHandler.https_request = do_request_

    def em_httpx(mod) -> None:
        def embrulhar(cls, assincrono: bool) -> None:
            original = cls.send

            def ajustar(request) -> None:
                try:
                    if generico(request.headers.get("user-agent")):
                        request.headers["User-Agent"] = ua_para(request.url)
                except Exception:  # noqa: BLE001
                    pass

            if assincrono:
                async def send(self, request, *a, **k):
                    ajustar(request)
                    return await original(self, request, *a, **k)
            else:
                def send(self, request, *a, **k):
                    ajustar(request)
                    return original(self, request, *a, **k)
            cls.send = send

        embrulhar(mod.Client, False)
        embrulhar(mod.AsyncClient, True)

    alvos = {"requests.adapters": em_requests, "urllib.request": em_urllib, "httpx._client": em_httpx}

    import importlib.abc

    class _Gancho(importlib.abc.MetaPathFinder):
        """Ajusta o módulo DEPOIS que ele carrega: nada é importado à toa no início."""

        def find_spec(self, nome, caminho, alvo=None):
            ajuste = alvos.get(nome)
            if ajuste is None:
                return None
            for finder in sys.meta_path:
                if finder is self or not hasattr(finder, "find_spec"):
                    continue
                spec = finder.find_spec(nome, caminho, alvo)
                if spec is not None:
                    break
            else:
                return None
            loader = spec.loader
            exec_original = getattr(loader, "exec_module", None)
            if exec_original is None:
                return spec

            def exec_module(modulo):
                exec_original(modulo)
                try:
                    ajuste(modulo)
                except Exception:  # noqa: BLE001
                    pass

            loader.exec_module = exec_module
            return spec

    sys.meta_path.insert(0, _Gancho())
    # Já importado antes de nós (raro: o site importa pouco), ajusta na hora.
    for nome, ajuste in alvos.items():
        if nome in sys.modules:
            try:
                ajuste(sys.modules[nome])
            except Exception:  # noqa: BLE001
                pass


try:
    _instalar()
except Exception:  # noqa: BLE001
    pass
