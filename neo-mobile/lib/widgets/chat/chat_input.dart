import 'package:flutter/material.dart';

import '../../config/theme.dart';
import '../../providers/chat_provider.dart';
import '../common/glass.dart';

class ChatInput extends StatefulWidget {
  const ChatInput({
    super.key,
    required this.chat,
    required this.onAttach,
    required this.onLive,
    required this.onModel,
  });
  final ChatProvider chat;
  final VoidCallback onAttach;
  final VoidCallback onLive;
  final VoidCallback onModel;

  @override
  State<ChatInput> createState() => _ChatInputState();
}

class _ChatInputState extends State<ChatInput> {
  final _text = TextEditingController();
  final _focus = FocusNode();
  bool _expanded = false;

  @override
  void dispose() {
    _text.dispose();
    _focus.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    final chat = widget.chat;
    final text = _text.text.trim();
    final originalCount = chat.messages.length;
    _focus.unfocus();
    await chat.send(text);
    if (!mounted) return;
    if (chat.error == null || chat.messages.length > originalCount) {
      _text.clear();
    }
    if (chat.error == null) setState(() => _expanded = false);
  }

  void _expand() {
    setState(() => _expanded = true);
    _focus.requestFocus();
  }

  @override
  Widget build(BuildContext context) {
    final chat = widget.chat;
    final enabled = chat.ready && !chat.sending && !chat.loading;
    final canSend =
        enabled &&
        (_text.text.trim().isNotEmpty || chat.attachments.isNotEmpty);
    final attach = GlassButton(
      asset: Art.attach,
      label: 'Adicionar anexos',
      onTap: enabled ? widget.onAttach : null,
      size: 42,
    );
    final live = GlassButton(
      asset: Art.mic,
      label: 'Live',
      onTap: enabled ? widget.onLive : null,
      size: 42,
      lit: true,
    );
    final send = GlassButton(
      asset: Art.send,
      label: chat.sending ? 'Interromper' : 'Enviar mensagem',
      size: 39,
      onTap: chat.sending
          ? (chat.canStop ? chat.stop : null)
          : (canSend ? _submit : null),
      child: chat.sending ? const Icon(Icons.stop_rounded, size: 18) : null,
    );
    return Padding(
      padding: const EdgeInsets.fromLTRB(18, 6, 18, 10),
      child: Glass(
        radius: 29,
        blur: 16,
        clear: true,
        child: Padding(
          padding: EdgeInsets.fromLTRB(
            12,
            _expanded ? 10 : 12,
            11,
            _expanded ? 17 : 12,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              if (chat.attachments.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: SizedBox(
                    height: 36,
                    child: ListView(
                      scrollDirection: Axis.horizontal,
                      children: [
                        for (final item in chat.attachments)
                          Padding(
                            padding: const EdgeInsets.only(right: 5),
                            child: InputChip(
                              avatar: const NeoArt(Art.file),
                              label: Text(item.name),
                              onDeleted: chat.sending
                                  ? null
                                  : () => chat.removeAttachment(item),
                            ),
                          ),
                      ],
                    ),
                  ),
                ),
              if (_expanded)
                Padding(
                  padding: const EdgeInsets.only(left: 5, bottom: 8),
                  child: Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _text,
                          focusNode: _focus,
                          minLines: 1,
                          maxLines: 4,
                          readOnly: !enabled,
                          textCapitalization: TextCapitalization.sentences,
                          onChanged: (_) => setState(() {}),
                          decoration: const InputDecoration(
                            isDense: true,
                            contentPadding: EdgeInsets.symmetric(vertical: 8),
                            hintText: 'Mensagem para o Neo…',
                          ),
                        ),
                      ),
                      IconButton(
                        tooltip: 'Recolher campo',
                        onPressed: () {
                          _focus.unfocus();
                          setState(() => _expanded = false);
                        },
                        icon: const NeoArt(Art.down),
                      ),
                    ],
                  ),
                ),
              Row(
                children: [
                  attach,
                  if (_expanded) ...[
                    const SizedBox(width: 7),
                    Expanded(
                      child: Align(
                        alignment: Alignment.centerLeft,
                        child: TextButton(
                          onPressed: enabled ? widget.onModel : null,
                          style: TextButton.styleFrom(
                            padding: const EdgeInsets.symmetric(horizontal: 4),
                          ),
                          child: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              Flexible(
                                child: Text(
                                  chat.model?.label ?? 'Modelo',
                                  overflow: TextOverflow.ellipsis,
                                  style: const TextStyle(
                                    color: NeoColors.muted,
                                    fontSize: 13,
                                  ),
                                ),
                              ),
                              const SizedBox(width: 5),
                              const NeoArt(Art.chevron),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ] else
                    Expanded(
                      child: TextButton(
                        onPressed: enabled ? _expand : null,
                        style: TextButton.styleFrom(
                          alignment: Alignment.centerLeft,
                          padding: const EdgeInsets.symmetric(horizontal: 12),
                        ),
                        child: Text(
                          _text.text.trim().isEmpty ? 'Mensagem…' : _text.text,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(fontSize: 15),
                        ),
                      ),
                    ),
                  live,
                  const SizedBox(width: 7),
                  send,
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}
