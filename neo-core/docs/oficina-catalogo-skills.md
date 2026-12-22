# Catálogo de skills da Oficina

Em **Configurações do bot → Skills e ferramentas → Adicionar skills**, o catálogo abre em um modal. A página inicial destaca skills pelo número de estrelas do repositório no GitHub e pelo número de bots ativos da conta que têm cada skill instalada. A busca mostra origem, avatar do publicador, idioma e data de atualização quando disponíveis. A API pública da SkillsMP não fornece notas nem contagem de downloads.

Escolha **Instalar** para usar a skill no próximo turno do Claude ou Codex. Use **Remover** na barra lateral para revogar a instalação. Em salas que usam um perfil publicado, o bot segue o perfil publicado da sala.

O Core consulta a SkillsMP sem chave por padrão. A variável de ambiente opcional `SKILLSMP_API_KEY` usa a cota da conta. Os destaques reúnem buscas por temas, com cache de dez minutos no Core. A instalação importa uma cópia do `SKILL.md` público do GitHub com até 64 KiB. O arquivo é guardado por conta e bot e só o nome, a descrição e o corpo em Markdown vão ao host. Scripts, arquivos auxiliares, hooks e permissões do repositório ficam fora da importação.

O host carrega o documento no plugin local do Claude ou na pasta de skills do Codex. Uma mudança na lista abre uma nova sessão nativa no próximo turno da sala, com o histórico remontado pelo Core. A skill Zion continua seguindo o acesso do perfil e da sala.

Para disponibilizar o recurso, aplique a revisão Alembic `sk1a2b3c4d5e` e atualize o Core e o Neo Desktop juntos.

## Verificação em 18/12/2026

O teste HTTP usou a SkillsMP e o GitHub reais para buscar, instalar, listar e remover a skill `perfect-docs` em Postgres descartável. A suíte da Oficina conferiu o isolamento por bot, a retomada com a mesma lista e a abertura de uma nova sessão após adicionar ou remover uma skill. A sondagem ACP confirmou a descoberta de uma skill de teste no Claude e no Codex e sua ausência no perfil sem a instalação.
