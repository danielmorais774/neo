"""Jobs — trabalho assíncrono do Neo em segundo plano.

O :class:`JobManager` consome a tabela ``agent_job``: reivindica jobs prontos,
roda no sandbox (workbench) sem bloquear o chat, marca o resultado e aciona o
:class:`ProactiveDispatcher` para entregar a resposta de volta na conversa.

Tools ``neo_bash_background`` + ``job_*`` são oferecidas inline ao núcleo
cognitivo (ver ``docs/workbench-background-jobs-plan.md``).
"""

from core.jobs.manager import JobManager
from core.jobs.executor import JobToolExecutor
from core.jobs.dispatcher import ProactiveDispatcher
from core.jobs.runner_browser import build_browser_runner
from core.jobs.runner_browser_local import build_browser_local_runner
from core.jobs.runner_download_watch import build_download_watch_runner
from core.jobs.runner_deep_read import build_deep_read_runner
from core.jobs.runner_noticias import build_noticias_runner
from core.jobs.runner_claude import build_claude_runner
from core.jobs.runner_claude_sessao import build_claude_sessao_runner
from core.jobs.tools import JOB_TOOLS, JOB_TOOL_NAMES, NOTICIAS_TOOLS

__all__ = [
    "JobManager",
    "JobToolExecutor",
    "ProactiveDispatcher",
    "build_browser_runner",
    "build_browser_local_runner",
    "build_download_watch_runner",
    "build_deep_read_runner",
    "build_noticias_runner",
    "build_claude_runner",
    "build_claude_sessao_runner",
    "JOB_TOOLS",
    "JOB_TOOL_NAMES",
    "NOTICIAS_TOOLS",
]
