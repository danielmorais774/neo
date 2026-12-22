import 'package:shared_preferences/shared_preferences.dart';

class ServerConfig {
  const ServerConfig({
    required this.host,
    required this.httpPort,
    required this.grpcPort,
    required this.tls,
    required this.voice,
  });

  final String host;
  final int httpPort;
  final int grpcPort;
  final bool tls;
  final Uri? voice;

  bool get configured => host.isNotEmpty;

  Uri http(String path, [Map<String, String>? query]) => Uri(
    scheme: tls ? 'https' : 'http',
    host: host,
    port: httpPort,
    path: path,
    queryParameters: query,
  );

  String get authority => http('').origin;
}

class AppConfig {
  AppConfig(this.prefs);

  final SharedPreferences prefs;
  static const _defaultHost = String.fromEnvironment('NEO_CORE_HOST');
  static const _defaultHttp = int.fromEnvironment(
    'NEO_CORE_HTTP_PORT',
    defaultValue: 8000,
  );
  static const _defaultGrpc = int.fromEnvironment(
    'NEO_CORE_GRPC_PORT',
    defaultValue: 50051,
  );
  static const _defaultTls = bool.fromEnvironment('NEO_CORE_TLS');
  static const _defaultVoice = String.fromEnvironment('NEO_VOICE_WS_URL');

  ServerConfig get server {
    final oldHost = prefs.getString('grpc_host');
    final host =
        prefs.getString('core_host') ??
        (oldHost == null || oldHost == '192.168.1.100'
            ? _defaultHost
            : oldHost);
    final voice = prefs.getString('voice_url') ?? _defaultVoice;
    return ServerConfig(
      host: host,
      httpPort: prefs.getInt('http_port') ?? _defaultHttp,
      grpcPort: prefs.getInt('grpc_port') ?? _defaultGrpc,
      tls: prefs.getBool('core_tls') ?? _defaultTls,
      voice: voice.isEmpty ? null : Uri.tryParse(voice),
    );
  }

  Future<void> save(ServerConfig server) async {
    await Future.wait([
      prefs.setString('core_host', server.host),
      prefs.setInt('http_port', server.httpPort),
      prefs.setInt('grpc_port', server.grpcPort),
      prefs.setBool('core_tls', server.tls),
      prefs.setString('voice_url', server.voice?.toString() ?? ''),
    ]);
  }
}
