import 'package:flutter/material.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../config/theme.dart';
import '../../models/chat_message.dart';
import '../common/glass.dart';

class ChatBubble extends StatelessWidget {
  const ChatBubble({super.key, required this.message, required this.onFile});
  final ChatMessage message;
  final ValueChanged<ChatFile> onFile;

  @override
  Widget build(BuildContext context) {
    final user = message.role == 'user';
    return Padding(
      padding: const EdgeInsets.only(bottom: 22),
      child: Align(
        alignment: user ? Alignment.centerRight : Alignment.centerLeft,
        child: FractionallySizedBox(
          alignment: user ? Alignment.centerRight : Alignment.centerLeft,
          widthFactor: user ? .79 : 1,
          child: Container(
            padding: user ? const EdgeInsets.all(16) : EdgeInsets.zero,
            decoration: user
                ? const BoxDecoration(
                    color: Color(0xff262628),
                    borderRadius: BorderRadius.only(
                      topLeft: Radius.circular(22),
                      topRight: Radius.circular(22),
                      bottomLeft: Radius.circular(22),
                      bottomRight: Radius.circular(6),
                    ),
                  )
                : null,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (!user) ...[
                  const Row(
                    children: [
                      NeoBadge(size: 32),
                      SizedBox(width: 9),
                      Text(
                        'Neo',
                        style: TextStyle(
                          fontSize: 14,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 12),
                ],
                if (message.text.isNotEmpty)
                  user
                      ? SelectableText(message.text)
                      : MarkdownBody(
                          data: message.text,
                          selectable: true,
                          bulletBuilder: (bullet) => switch (bullet.style) {
                            BulletStyle.orderedList => NeoBadge(
                              text: '${bullet.index + 1}',
                              size: 25,
                            ),
                            BulletStyle.unorderedList => const SizedBox(
                              width: 25,
                              child: Text('•', textAlign: TextAlign.center),
                            ),
                          },
                          onTapLink: (_, href, _) async {
                            final url = Uri.tryParse(href ?? '');
                            if (url == null ||
                                !['https', 'http'].contains(url.scheme)) {
                              return;
                            }
                            try {
                              if (await launchUrl(
                                url,
                                mode: LaunchMode.externalApplication,
                              )) {
                                return;
                              }
                            } catch (_) {
                              // The browser may be unavailable on the device.
                            }
                            if (context.mounted) {
                              ScaffoldMessenger.of(context).showSnackBar(
                                const SnackBar(
                                  content: Text(
                                    'Não foi possível abrir o link.',
                                  ),
                                ),
                              );
                            }
                          },
                          styleSheet:
                              MarkdownStyleSheet.fromTheme(
                                Theme.of(context),
                              ).copyWith(
                                p: const TextStyle(
                                  color: NeoColors.text,
                                  fontSize: 16,
                                  height: 1.5,
                                ),
                                listIndent: 35,
                                blockquoteDecoration: BoxDecoration(
                                  color: NeoColors.panel,
                                  borderRadius: BorderRadius.circular(16),
                                  border: Border.all(color: NeoColors.line),
                                ),
                                codeblockDecoration: BoxDecoration(
                                  color: NeoColors.panel,
                                  borderRadius: BorderRadius.circular(12),
                                ),
                              ),
                        ),
                for (final file in message.files)
                  TextButton.icon(
                    icon: const NeoArt(Art.file),
                    label: Text(file.name),
                    onPressed: () => onFile(file),
                  ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
