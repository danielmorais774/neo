import 'dart:async';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:url_launcher/url_launcher.dart';

import '../config/theme.dart';
import '../models/chat_message.dart';
import '../providers/chat_provider.dart';
import '../services/core_api.dart';
import '../widgets/chat/chat_bubble.dart';
import '../widgets/chat/chat_input.dart';
import '../widgets/common/app_drawer.dart';
import '../widgets/common/glass.dart';
import 'live_screen.dart';
import 'settings_screen.dart';

enum _AttachmentSource { photo, file, camera }

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key, required this.chat});
  final ChatProvider chat;

  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> with WidgetsBindingObserver {
  final _scaffold = GlobalKey<ScaffoldState>();
  final _footer = GlobalKey();
  final _scroll = ScrollController();
  final _picker = ImagePicker();
  bool _settings = false;
  bool _picking = false;
  String? _view;
  int _count = 0;
  double _footerHeight = 100;

  ChatProvider get chat => widget.chat;

  void _measureFooter() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final height = _footer.currentContext?.size?.height;
      if (height != null && height != _footerHeight) {
        setState(() => _footerHeight = height);
      }
    });
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    chat.addListener(_onChat);
    unawaited(_initialize());
  }

  Future<void> _initialize() async {
    await chat.initialize();
    try {
      final response = await _picker.retrieveLostData();
      if (!mounted || response.isEmpty) return;
      for (final file in response.files ?? <XFile>[]) {
        chat.addAttachment(DraftAttachment(file.path, file.name));
      }
    } catch (_) {
      // No Android activity result is available on some hosts.
    }
  }

  void _onChat() {
    if (!mounted) return;
    final view = (chat.channel?['slug'] as String?) ?? chat.sessionId;
    final count = chat.messages.length;
    if (!_settings &&
        (view != _view || (chat.channel == null && count > _count))) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (!mounted || !_scroll.hasClients) return;
        _scroll.jumpTo(
          chat.channel == null ? _scroll.position.maxScrollExtent : 0,
        );
      });
    }
    _view = view;
    _count = count;
    setState(() {});
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (!mounted) return;
    if (state == AppLifecycleState.resumed && chat.ready) {
      unawaited(chat.refreshDirectory());
    }
  }

  @override
  void dispose() {
    chat.removeListener(_onChat);
    WidgetsBinding.instance.removeObserver(this);
    _scroll.dispose();
    super.dispose();
  }

  void _notice(String text) {
    if (mounted) {
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(text)));
    }
  }

  void _navigate(bool settings, [VoidCallback? action]) {
    _scaffold.currentState?.closeDrawer();
    FocusManager.instance.primaryFocus?.unfocus();
    setState(() => _settings = settings);
    action?.call();
  }

  void _openDrawer() {
    FocusManager.instance.primaryFocus?.unfocus();
    if (chat.ready) unawaited(chat.refreshDirectory());
    _scaffold.currentState?.openDrawer();
  }

  Future<void> _privacy() => showNeoSheet<void>(
    context,
    title: 'Privacidade',
    subtitle: 'Preferências para esta conversa.',
    graphite: true,
    content: (context) => Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const SheetOption(
          asset: Art.lock,
          title: 'Modo privado',
          trailing: Text(
            'Indisponível',
            style: TextStyle(color: NeoColors.muted, fontSize: 12),
          ),
        ),
        const SheetOption(
          asset: Art.memory,
          title: 'Memória da conversa',
          trailing: Text(
            'Padrão',
            style: TextStyle(color: NeoColors.muted, fontSize: 12),
          ),
        ),
        StatefulBuilder(
          builder: (context, redraw) => SwitchListTile(
            contentPadding: EdgeInsets.zero,
            title: const Text('Ocultar a tela ao sair'),
            value: chat.coverOnPause,
            onChanged: (value) async {
              await chat.setCoverOnPause(value);
              if (context.mounted) redraw(() {});
            },
          ),
        ),
        const SizedBox(height: 6),
        NeoAction('Concluir', () => Navigator.pop(context), primary: true),
      ],
    ),
  );

  Future<void> _models() async {
    FocusManager.instance.primaryFocus?.unfocus();
    final current = chat.model;
    await showNeoSheet<void>(
      context,
      title: 'Selecionar modelo',
      subtitle: 'Modelo para a próxima mensagem.',
      content: (context) => Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          SheetOption(
            asset: Art.automatic,
            title: 'Automático',
            subtitle: 'O Neo escolhe o modelo',
            selected: current == null,
            onTap: () {
              chat.selectModel(null);
              Navigator.pop(context);
            },
          ),
          for (final option in chat.models)
            SheetOption(
              asset: option == chat.models.first ? Art.audioModel : Art.file,
              title: option.label,
              subtitle: option.description.isEmpty
                  ? option.provider
                  : '${option.provider} · ${option.description}',
              selected: identical(option, current),
              onTap: () {
                chat.selectModel(option);
                Navigator.pop(context);
              },
            ),
        ],
      ),
    );
  }

  Future<void> _attachments() async {
    if (_picking) return;
    FocusManager.instance.primaryFocus?.unfocus();
    final source = await showNeoSheet<_AttachmentSource>(
      context,
      title: 'Adicionar anexos',
      subtitle: 'Escolha o que enviar com a mensagem.',
      content: (context) => Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          SheetOption(
            asset: Art.photos,
            title: 'Fotos',
            subtitle: 'Escolher da fototeca',
            onTap: () => Navigator.pop(context, _AttachmentSource.photo),
          ),
          SheetOption(
            asset: Art.file,
            title: 'Arquivos',
            subtitle: 'Escolher em Arquivos',
            onTap: () => Navigator.pop(context, _AttachmentSource.file),
          ),
          SheetOption(
            asset: Art.camera,
            title: 'Câmera',
            subtitle: 'Tirar uma foto agora',
            onTap: () => Navigator.pop(context, _AttachmentSource.camera),
          ),
        ],
      ),
    );
    if (!mounted || source == null || _picking) return;
    final view = _view;
    _picking = true;
    try {
      final files = switch (source) {
        _AttachmentSource.photo => [
          for (final file in await _picker.pickMultiImage())
            DraftAttachment(file.path, file.name),
        ],
        _AttachmentSource.file => [
          for (final file in await FilePicker.pickFiles())
            if (file.path case final path?) DraftAttachment(path, file.name),
        ],
        _AttachmentSource.camera => [
          if (await _picker.pickImage(source: ImageSource.camera)
              case final file?)
            DraftAttachment(file.path, file.name),
        ],
      };
      if (!mounted || view != _view) return;
      for (final file in files) {
        chat.addAttachment(file);
      }
    } catch (_) {
      _notice(
        'Não foi possível abrir o seletor. Confira as permissões do aparelho.',
      );
    } finally {
      _picking = false;
    }
  }

  Future<void> _live() async {
    if (chat.server.voice == null) {
      _notice('Preencha o endereço do Neo Voice em Configurações.');
      _navigate(true);
      return;
    }
    FocusManager.instance.primaryFocus?.unfocus();
    await Navigator.of(
      context,
    ).push<void>(MaterialPageRoute(builder: (_) => LiveScreen(chat: chat)));
  }

  Future<void> _file(ChatFile file) async {
    try {
      final url = await chat.fileUrl(file.id);
      if (!await launchUrl(url, mode: LaunchMode.externalApplication)) {
        _notice('Não foi possível abrir o arquivo.');
      }
    } catch (e) {
      _notice(plainError(e));
    }
  }

  Future<void> _createChannel() async {
    _scaffold.currentState?.closeDrawer();
    final name = await showDialog<String>(
      context: context,
      builder: (_) => const _ChannelDialog(),
    );
    if (!mounted || name == null) return;
    try {
      await chat.createChannel(name);
      if (mounted) setState(() => _settings = false);
    } catch (e) {
      _notice(plainError(e));
    }
  }

  @override
  Widget build(BuildContext context) {
    final topInset = MediaQuery.paddingOf(context).top;
    final channel = chat.channel;
    final title = _settings ? 'Ajustes' : (channel == null ? null : 'Canais');
    if (!_settings) _measureFooter();
    return Scaffold(
      key: _scaffold,
      drawer: AppDrawer(
        chat: chat,
        onNew: () => _navigate(false, chat.newChat),
        onSession: (id) => _navigate(false, () => chat.openSession(id)),
        onChannel: (item) => _navigate(false, () => chat.openChannel(item)),
        onCreateChannel: _createChannel,
        onSettings: () => _navigate(true),
      ),
      body: SafeArea(
        top: false,
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 650),
            child: Stack(
              children: [
                Positioned.fill(
                  child: _settings
                      ? SettingsScreen(chat: chat, topInset: topInset + 50)
                      : _conversation(channel, topInset),
                ),
                if (topInset > 0)
                  Positioned(
                    top: 0,
                    left: 0,
                    right: 0,
                    height: topInset + 24,
                    child: const StatusBarBlur(),
                  ),
                if (!_settings)
                  Positioned(
                    left: 0,
                    right: 0,
                    bottom: 0,
                    child: NotificationListener<SizeChangedLayoutNotification>(
                      onNotification: (_) {
                        _measureFooter();
                        return false;
                      },
                      child: SizeChangedLayoutNotifier(
                        child: Column(
                          key: _footer,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            if (chat.status case final status?)
                              Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 24,
                                ),
                                child: Text(
                                  status,
                                  style: const TextStyle(
                                    color: NeoColors.muted,
                                    fontSize: 13,
                                  ),
                                ),
                              ),
                            if (chat.error case final error?)
                              Padding(
                                padding: const EdgeInsets.symmetric(
                                  horizontal: 24,
                                ),
                                child: Text(error),
                              ),
                            ChatInput(
                              key: ValueKey(chat.viewRevision),
                              chat: chat,
                              onAttach: _attachments,
                              onLive: _live,
                              onModel: _models,
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                Positioned(
                  top: topInset,
                  left: 0,
                  right: 0,
                  child: NeoHeader(
                    title: title,
                    onMenu: _openDrawer,
                    onPrivacy: _privacy,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _conversation(Json? channel, double topInset) {
    if (chat.connecting) {
      return const SafeArea(child: Center(child: CircularProgressIndicator()));
    }
    if (!chat.ready) {
      return Center(
        child: Padding(
          padding: EdgeInsets.fromLTRB(24, topInset + 24, 24, 24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 330),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                const NeoBadge(size: 44),
                const SizedBox(height: 12),
                Text(
                  chat.connectionError ??
                      (chat.server.configured
                          ? 'Pareie este aparelho com sua Conta Neo.'
                          : 'Configure o endereço do Neo Core para começar.'),
                  textAlign: TextAlign.center,
                  style: const TextStyle(color: NeoColors.muted),
                ),
                const SizedBox(height: 13),
                NeoAction(
                  'Abrir configurações',
                  () => _navigate(true),
                  primary: true,
                ),
                if (chat.connectionError != null)
                  TextButton(
                    onPressed: chat.initialize,
                    child: const Text('Tentar novamente'),
                  ),
              ],
            ),
          ),
        ),
      );
    }
    if (channel != null) return _channel(channel, topInset);
    if (chat.loading) {
      return const SafeArea(child: Center(child: CircularProgressIndicator()));
    }
    if (chat.messages.isEmpty) {
      return const SafeArea(
        child: Center(
          child: Text(
            'Como posso ajudar?',
            style: TextStyle(fontSize: 22, fontWeight: FontWeight.w600),
          ),
        ),
      );
    }
    return ListView.builder(
      controller: _scroll,
      padding: EdgeInsets.fromLTRB(24, topInset + 74, 24, _footerHeight + 8),
      itemCount: chat.messages.length,
      itemBuilder: (context, index) {
        final message = chat.messages[index];
        final at = message.at;
        final showDate =
            at != null &&
            (index == 0 ||
                !DateUtils.isSameDay(at, chat.messages[index - 1].at));
        return Column(
          children: [
            if (showDate)
              Padding(
                padding: const EdgeInsets.only(bottom: 22),
                child: Text(
                  _date(at),
                  style: const TextStyle(fontSize: 12, color: NeoColors.muted),
                ),
              ),
            ChatBubble(message: message, onFile: _file),
          ],
        );
      },
    );
  }

  String _date(DateTime at) {
    final local = MaterialLocalizations.of(context);
    final date = DateUtils.isSameDay(at, DateTime.now())
        ? 'Hoje'
        : local.formatCompactDate(at);
    return '$date, ${local.formatTimeOfDay(TimeOfDay.fromDateTime(at))}';
  }

  Widget _channel(Json channel, double topInset) => RefreshIndicator(
    edgeOffset: topInset,
    onRefresh: chat.refreshBlocks,
    child: ListView(
      controller: _scroll,
      physics: const AlwaysScrollableScrollPhysics(),
      padding: EdgeInsets.fromLTRB(24, topInset + 82, 24, _footerHeight + 14),
      children: [
        Text(
          '# ${channel['name'] ?? channel['slug']}',
          style: const TextStyle(
            fontSize: 38,
            fontWeight: FontWeight.w700,
            letterSpacing: -1.2,
          ),
        ),
        Text(
          channelDescription(channel),
          style: const TextStyle(color: NeoColors.muted),
        ),
        const SizedBox(height: 16),
        if (chat.loading && chat.blocks.isEmpty)
          const Center(child: CircularProgressIndicator()),
        if (!chat.loading && chat.blocks.isEmpty)
          const Text('Nenhuma mensagem neste canal.'),
        for (var i = 0; i < chat.blocks.length; i++) ...[
          if (serverDate(chat.blocks[i]['last_activity_at']) case final at?)
            if (i == 0 ||
                !DateUtils.isSameDay(
                  at,
                  serverDate(chat.blocks[i - 1]['last_activity_at']),
                ))
              Padding(
                padding: const EdgeInsets.only(bottom: 16),
                child: Text(
                  DateUtils.isSameDay(at, DateTime.now())
                      ? 'Hoje'
                      : MaterialLocalizations.of(context).formatCompactDate(at),
                  style: const TextStyle(fontSize: 13, color: NeoColors.muted),
                ),
              ),
          _block(chat.blocks[i]),
        ],
        for (final message in chat.messages)
          ChatBubble(message: message, onFile: _file),
        if (chat.hasOlderBlocks)
          TextButton(
            onPressed: chat.loading
                ? null
                : () => chat.refreshBlocks(older: true),
            child: const Text('Ver blocos anteriores'),
          ),
      ],
    ),
  );

  Widget _block(Json block) {
    final list = jsonRows(block['messages'])
        .where((msg) => msg['source'] != 'schedule' && msg['silenced'] == null)
        .toList();
    final preview = list.lastOrNull;
    final title = block['title'] as String? ?? 'Conversa';
    final at = serverDate(block['last_activity_at']);
    final kind = switch ((block['key'] as String? ?? '').split(':').first) {
      'routine' => 'Rotina',
      'reminder' => 'Lembrete',
      'task' => 'Agendamento',
      _ => 'Conversa',
    };
    final author = preview?['role'] == 'user' ? 'Você' : 'Neo';
    return Container(
      margin: const EdgeInsets.only(bottom: 20),
      decoration: BoxDecoration(
        color: NeoColors.panel,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: NeoColors.line),
      ),
      child: InkWell(
        borderRadius: BorderRadius.circular(20),
        onTap: () {
          final id = block['session_id'] as String;
          _navigate(false, () => chat.openSession(id));
        },
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  NeoBadge(text: title.characters.firstOrNull ?? 'N', size: 34),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          title,
                          style: const TextStyle(fontWeight: FontWeight.w600),
                        ),
                        Text(
                          at == null
                              ? author
                              : '$author  ·  ${MaterialLocalizations.of(context).formatTimeOfDay(TimeOfDay.fromDateTime(at))}',
                          style: const TextStyle(
                            fontSize: 12,
                            color: NeoColors.muted,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
              if (preview?['content'] case final String text) ...[
                const SizedBox(height: 11),
                Text(text, maxLines: 4, overflow: TextOverflow.ellipsis),
              ],
              const SizedBox(height: 10),
              Text(
                kind,
                style: const TextStyle(
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ChannelDialog extends StatefulWidget {
  const _ChannelDialog();

  @override
  State<_ChannelDialog> createState() => _ChannelDialogState();
}

class _ChannelDialogState extends State<_ChannelDialog> {
  final _name = TextEditingController();

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  void _submit() {
    final name = _name.text.trim();
    if (name.isNotEmpty) Navigator.pop(context, name);
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Criar canal'),
    content: TextField(
      controller: _name,
      autofocus: true,
      decoration: const InputDecoration(hintText: 'Nome do canal'),
      onSubmitted: (_) => _submit(),
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.pop(context),
        child: const Text('Cancelar'),
      ),
      TextButton(onPressed: _submit, child: const Text('Criar')),
    ],
  );
}
