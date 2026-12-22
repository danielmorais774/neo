import '../services/core_api.dart';

class ChatFile {
  const ChatFile(this.id, this.name);
  final String id;
  final String name;
}

class ChatMessage {
  const ChatMessage(this.role, this.text, {this.at, this.files = const []});

  factory ChatMessage.fromJson(Json data) => ChatMessage(
    data['role'] as String? ?? 'assistant',
    data['content'] as String? ?? '',
    at: serverDate(data['timestamp'] ?? data['created_at']),
    files: [
      for (final file in jsonRows(data['files']))
        if (file['id'] is String)
          ChatFile(file['id'] as String, file['name'] as String? ?? 'Arquivo'),
    ],
  );

  final String role;
  final String text;
  final DateTime? at;
  final List<ChatFile> files;
}

DateTime? serverDate(Object? raw) {
  if (raw is num) return DateTime.fromMillisecondsSinceEpoch(raw.toInt());
  if (raw is! String || raw.isEmpty) return null;
  final zoned = RegExp(
    r'(Z|[+-]\d\d:?\d\d)$',
    caseSensitive: false,
  ).hasMatch(raw);
  return DateTime.tryParse(zoned ? raw : '${raw}Z')?.toLocal();
}

class ModelChoice {
  const ModelChoice(this.provider, this.id, this.label, this.description);

  final String provider;
  final String id;
  final String label;
  final String description;
}
