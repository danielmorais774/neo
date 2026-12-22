import 'package:flutter/material.dart';

import '../../config/theme.dart';
import '../../models/chat_message.dart';
import '../../providers/chat_provider.dart';
import '../../services/core_api.dart';
import 'glass.dart';

class AppDrawer extends StatefulWidget {
  const AppDrawer({
    super.key,
    required this.chat,
    required this.onNew,
    required this.onSession,
    required this.onChannel,
    required this.onCreateChannel,
    required this.onSettings,
  });

  final ChatProvider chat;
  final VoidCallback onNew;
  final ValueChanged<String> onSession;
  final ValueChanged<Json> onChannel;
  final VoidCallback onCreateChannel;
  final VoidCallback onSettings;

  @override
  State<AppDrawer> createState() => _AppDrawerState();
}

class _AppDrawerState extends State<AppDrawer> {
  final _scroll = ScrollController();
  final _channelKey = GlobalKey();
  String? _search;

  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final chat = widget.chat;
    final account = chat.account;
    final width = (MediaQuery.sizeOf(context).width - 60).clamp(220.0, 333.0);
    return Drawer(
      width: width,
      backgroundColor: const Color(0xff19191b),
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.horizontal(right: Radius.circular(32)),
        side: BorderSide(color: NeoColors.line),
      ),
      child: DecoratedBox(
        decoration: const BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [Color(0xff202022), Color(0xff141416)],
          ),
        ),
        child: SafeArea(
          child: Padding(
            padding: const EdgeInsets.fromLTRB(18, 7, 18, 11),
            child: Column(
              children: [
                Row(
                  children: [
                    const NeoBadge(size: 37),
                    const SizedBox(width: 10),
                    const Expanded(
                      child: Text(
                        'Neo',
                        style: TextStyle(
                          fontSize: 25,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    GlassButton(
                      asset: Art.close,
                      label: 'Fechar menu',
                      onTap: () => Navigator.pop(context),
                    ),
                  ],
                ),
                const SizedBox(height: 20),
                Expanded(
                  child: ListView(
                    controller: _scroll,
                    padding: EdgeInsets.zero,
                    children: [
                      _row(
                        'Nova conversa',
                        Art.newChat,
                        chat.sending ? null : widget.onNew,
                        selected: true,
                      ),
                      if (_search == null)
                        _row(
                          'Buscar conversas',
                          Art.search,
                          () => setState(() => _search = ''),
                        )
                      else
                        TextField(
                          autofocus: true,
                          decoration: InputDecoration(
                            hintText: 'Buscar conversas',
                            prefixIcon: const Center(
                              widthFactor: 1,
                              child: NeoArt(Art.search),
                            ),
                            suffixIcon: IconButton(
                              icon: const NeoArt(Art.close),
                              tooltip: 'Fechar busca',
                              onPressed: () => setState(() => _search = null),
                            ),
                          ),
                          onChanged: (query) => setState(() => _search = query),
                        ),
                      _row('Agentes e canais', Art.agents, () {
                        final target = _channelKey.currentContext;
                        if (target != null) {
                          Scrollable.ensureVisible(
                            target,
                            duration: const Duration(milliseconds: 220),
                          );
                        }
                        if (chat.ready) chat.refreshDirectory();
                      }),
                      const Divider(height: 24),
                      const Text(
                        'Conversas',
                        style: TextStyle(fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 3),
                      for (final session in chat.sessions.where(
                        (row) => (row['title'] as String? ?? '')
                            .toLowerCase()
                            .contains((_search ?? '').trim().toLowerCase()),
                      ))
                        _row(
                          session['title'] as String? ?? 'Conversa',
                          Art.message,
                          chat.sending
                              ? null
                              : () => widget.onSession(
                                  session['session_id'] as String,
                                ),
                          selected:
                              chat.channel == null &&
                              session['session_id'] == chat.sessionId,
                          trailing: _date(context, session['last_activity_at']),
                        ),
                      if (chat.sessions.isEmpty)
                        const Padding(
                          padding: EdgeInsets.symmetric(vertical: 10),
                          child: Text(
                            'Nenhuma conversa carregada',
                            style: TextStyle(
                              color: NeoColors.muted,
                              fontSize: 13,
                            ),
                          ),
                        ),
                      const SizedBox(height: 14),
                      Row(
                        key: _channelKey,
                        children: [
                          const Expanded(
                            child: Text(
                              'Canais',
                              style: TextStyle(fontWeight: FontWeight.w700),
                            ),
                          ),
                          IconButton(
                            tooltip: 'Criar canal',
                            visualDensity: VisualDensity.compact,
                            onPressed: chat.ready && !chat.sending
                                ? widget.onCreateChannel
                                : null,
                            icon: const NeoArt(Art.plus),
                          ),
                        ],
                      ),
                      for (final channel in chat.channels)
                        ListTile(
                          dense: true,
                          contentPadding: const EdgeInsets.symmetric(
                            horizontal: 7,
                          ),
                          horizontalTitleGap: 9,
                          minTileHeight: 49,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(12),
                          ),
                          leading: const NeoBadge(text: '#', size: 35),
                          title: Text(
                            channel['name'] as String? ??
                                channel['slug'] as String,
                            style: const TextStyle(
                              fontWeight: FontWeight.w600,
                              fontSize: 14,
                            ),
                          ),
                          subtitle: Text(
                            channelDescription(channel),
                            style: const TextStyle(
                              color: NeoColors.muted,
                              fontSize: 12,
                            ),
                          ),
                          selected: chat.channel?['slug'] == channel['slug'],
                          selectedTileColor: NeoColors.selected,
                          onTap: chat.sending
                              ? null
                              : () => widget.onChannel(channel),
                        ),
                      if (chat.directoryError case final message?)
                        TextButton(
                          onPressed: chat.refreshDirectory,
                          child: Text('$message Tentar novamente'),
                        ),
                    ],
                  ),
                ),
                const Divider(height: 24),
                _row(
                  'Configurações',
                  Art.settings,
                  widget.onSettings,
                  trailing: const NeoArt(Art.right),
                ),
                ListTile(
                  dense: true,
                  contentPadding: const EdgeInsets.symmetric(horizontal: 8),
                  minLeadingWidth: 36,
                  horizontalTitleGap: 10,
                  leading: CircleAvatar(
                    backgroundColor: NeoColors.selected,
                    foregroundColor: NeoColors.text,
                    radius: 18,
                    child: Text(account?.name.characters.firstOrNull ?? 'N'),
                  ),
                  title: Text(
                    account?.name ?? 'Conta Neo',
                    style: const TextStyle(fontWeight: FontWeight.w600),
                  ),
                  subtitle: Text(
                    account == null ? 'Parear aparelho' : 'Conta Neo',
                    style: const TextStyle(
                      color: NeoColors.muted,
                      fontSize: 12,
                    ),
                  ),
                  trailing: const NeoArt(Art.right),
                  onTap: widget.onSettings,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget? _date(BuildContext context, Object? raw) {
    final date = serverDate(raw);
    if (date == null) return null;
    return Text(
      DateUtils.isSameDay(date, DateTime.now())
          ? 'Hoje'
          : MaterialLocalizations.of(context).formatCompactDate(date),
      style: const TextStyle(color: NeoColors.muted, fontSize: 11),
    );
  }

  Widget _row(
    String title,
    String asset,
    VoidCallback? action, {
    bool selected = false,
    Widget? trailing,
  }) => Padding(
    padding: const EdgeInsets.only(bottom: 3),
    child: Material(
      color: selected ? NeoColors.selected : Colors.transparent,
      borderRadius: BorderRadius.circular(12),
      child: ListTile(
        dense: true,
        minTileHeight: 41,
        minLeadingWidth: 17,
        horizontalTitleGap: 10,
        contentPadding: const EdgeInsets.symmetric(horizontal: 11),
        leading: NeoArt(asset),
        title: Text(
          title,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: const TextStyle(fontSize: 14),
        ),
        trailing: trailing,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        onTap: action,
      ),
    ),
  );
}

String channelDescription(Json channel) => switch (channel['slug']) {
  'geral' => 'Avisos e rotina do Neo',
  'agenda' => 'Tarefas programadas',
  'live' => 'Sessões ao vivo',
  _ => (channel['description'] as String?) ?? 'Canal do Neo',
};
