import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:grpc/grpc.dart';
import 'package:uuid/uuid.dart';

import '../config/app_config.dart';
import '../generated/neo_desktop.pb.dart';
import '../models/chat_message.dart';
import '../services/auth_service.dart';
import '../services/core_api.dart';
import '../services/grpc_client.dart';

class DraftAttachment {
  const DraftAttachment(this.path, this.name);
  final String path;
  final String name;
}

class ChatProvider extends ChangeNotifier {
  ChatProvider(this.config, this.auth) : server = config.server;

  final AppConfig config;
  final AuthService auth;
  ServerConfig server;
  DeviceAccount? account;
  CoreApi? _api;
  NeoCoreGrpcClient? _grpc;
  CoreTurn? _turn;
  bool _disposed = false;

  bool connecting = false;
  bool sending = false;
  bool loading = false;
  String? status;
  String? error;
  String? connectionError;
  String? directoryError;
  List<Json> channels = [];
  List<Json> sessions = [];
  List<Json> blocks = [];
  bool hasOlderBlocks = false;
  List<ChatMessage> messages = [];
  final attachments = <DraftAttachment>[];
  List<ModelChoice> models = [];
  ModelChoice? model;
  Json? channel;
  String sessionId = const Uuid().v4();
  int _view = 0;
  int _directory = 0;

  int get viewRevision => _view;
  bool get ready =>
      account != null && _api != null && _grpc != null && !connecting;
  String get _sessionKey => 'neo.active.${server.authority}.${account!.userId}';
  bool get coverOnPause => config.prefs.getBool('cover_on_pause') ?? false;

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  Future<void> setCoverOnPause(bool value) async {
    await config.prefs.setBool('cover_on_pause', value);
    _notify();
  }

  Future<void> initialize() async {
    if (!server.configured || connecting || _disposed) return;
    connecting = true;
    connectionError = null;
    _notify();
    try {
      final identity = await auth.account(server.authority);
      if (_disposed) return;
      account = identity;
      if (identity == null) return;
      _api = CoreApi(server, account: identity);
      _grpc = NeoCoreGrpcClient(server);
      final api = _api!;
      final catalog = await api.catalog();
      final initialChannels = await api.channels();
      if (_disposed) return;
      models = [
        for (final provider in jsonRows(catalog['providers']))
          for (final option in jsonRows(provider['models']))
            if (provider['name'] is String && option['id'] is String)
              ModelChoice(
                provider['name'] as String,
                option['id'] as String,
                option['label'] as String? ?? option['id'] as String,
                option['description'] as String? ?? '',
              ),
      ];
      model = null;
      channels = initialChannels;
      unawaited(refreshDirectory());
      final saved = config.prefs.getString(_sessionKey);
      if (saved != null) unawaited(openSession(saved, restore: true));
    } catch (e) {
      if (e is CoreException && (e.status == 401 || e.status == 403)) {
        connectionError =
            'Pareamento recusado pelo servidor. Confira o endereço e gere um novo código.';
      } else {
        connectionError = plainError(e);
      }
      _clearClients();
    } finally {
      connecting = false;
      _notify();
    }
  }

  Future<void> test(ServerConfig candidate) async {
    final api = CoreApi(
      candidate,
      account: await auth.account(candidate.authority),
    );
    final grpc = NeoCoreGrpcClient(candidate);
    try {
      await Future.wait([
        api.catalog().onError<CoreException>((e, _) {
          if (api.account == null && (e.status == 401 || e.status == 403)) {
            return {};
          }
          throw e;
        }),
        grpc.check(),
      ]);
    } finally {
      api.close();
      await grpc.close();
    }
  }

  Future<void> saveServer(ServerConfig candidate) async {
    if (sending || connecting) {
      throw const CoreException('Aguarde a operação atual.');
    }
    await config.save(candidate);
    _clearClients();
    server = candidate;
    _resetView();
    await initialize();
  }

  Future<void> pair(String code) async {
    if (sending || connecting || !server.configured) {
      throw const CoreException('Configure o Neo Core antes de parear.');
    }
    final id = await auth.deviceId();
    final api = CoreApi(server);
    try {
      final identity = await api.pair(code, id);
      await auth.save(server.authority, identity);
    } finally {
      api.close();
    }
    _clearClients();
    _resetView();
    await initialize();
  }

  Future<void> unpair() async {
    if (sending || connecting) {
      throw const CoreException('Aguarde a operação atual.');
    }
    final current = account;
    if (current == null) return;
    final api = CoreApi(server, account: current);
    try {
      await api.unpair(current.deviceId);
    } on CoreException catch (e) {
      if (e.status != 401 && e.status != 404) rethrow;
    } finally {
      api.close();
    }
    await config.prefs.remove(_sessionKey);
    await auth.remove(server.authority);
    _clearClients();
    _resetView();
    _notify();
  }

  void _clearClients() {
    _api?.close();
    _api = null;
    final grpc = _grpc;
    _grpc = null;
    if (grpc != null) unawaited(grpc.close());
  }

  void _resetView() {
    _directory++;
    account = null;
    sessions = [];
    channels = [];
    models = [];
    model = null;
    directoryError = null;
    _newView();
    channel = null;
    sessionId = const Uuid().v4();
  }

  void _newView() {
    _view++;
    messages = [];
    blocks = [];
    hasOlderBlocks = false;
    attachments.clear();
    error = null;
    loading = false;
  }

  Future<void> refreshDirectory() async {
    final api = _api;
    if (api == null) return;
    final request = ++_directory;
    directoryError = null;
    await Future.wait([
      api
          .channels()
          .then((data) {
            if (request == _directory) channels = data;
          })
          .catchError((Object e) {
            if (request == _directory) directoryError = plainError(e);
          }),
      Future.wait([
            api.sessions(mobileService),
            api.sessions('neo-desktop-tauri'),
          ])
          .then((data) {
            if (request != _directory) return;
            sessions = data.expand((rows) => rows).toList()
              ..sort((a, b) {
                final left =
                    serverDate(a['last_activity_at'])?.millisecondsSinceEpoch ??
                    0;
                final right =
                    serverDate(b['last_activity_at'])?.millisecondsSinceEpoch ??
                    0;
                return right.compareTo(left);
              });
          })
          .catchError((Object e) {
            if (request == _directory) directoryError = plainError(e);
          }),
    ]);
    if (request == _directory) _notify();
  }

  void newChat() {
    if (sending) return;
    _newView();
    channel = null;
    sessionId = const Uuid().v4();
    if (account != null) unawaited(config.prefs.remove(_sessionKey));
    _notify();
  }

  Future<void> openSession(String id, {bool restore = false}) async {
    final api = _api;
    if (api == null || sending) return;
    _newView();
    final view = _view;
    channel = null;
    sessionId = id;
    loading = true;
    _notify();
    try {
      final history = await api.history(id);
      if (view != _view) return;
      messages = history.map(ChatMessage.fromJson).toList();
      if (!restore) await config.prefs.setString(_sessionKey, id);
    } on CoreException catch (e) {
      if (view != _view) return;
      if (restore && e.status == 404) {
        newChat();
      } else {
        error = plainError(e);
      }
    } catch (e) {
      if (view == _view) error = plainError(e);
    } finally {
      if (view == _view) {
        loading = false;
        _notify();
      }
    }
  }

  Future<void> openChannel(Json selected) async {
    if (sending || _api == null) return;
    _newView();
    channel = selected;
    await refreshBlocks();
  }

  Future<void> refreshBlocks({bool older = false}) async {
    final slug = channel?['slug'] as String?;
    if (slug == null || _api == null || loading) return;
    final view = _view;
    final before = older && blocks.isNotEmpty
        ? blocks.last['last_activity_at'] as String?
        : null;
    loading = true;
    error = null;
    _notify();
    try {
      final data = await _api!.blocks(slug, before: before);
      if (view != _view) return;
      blocks = before == null ? data : [...blocks, ...data];
      hasOlderBlocks =
          data.length == 20 && data.last['last_activity_at'] != null;
      messages = [];
    } catch (e) {
      if (view == _view) error = plainError(e);
    } finally {
      if (view == _view) {
        loading = false;
        _notify();
      }
    }
  }

  Future<void> createChannel(String name) async {
    final api = _api;
    if (api == null || sending) return;
    final created = await api.createChannel(name);
    if (api != _api || _disposed) return;
    await openChannel(created);
    unawaited(refreshDirectory());
  }

  void selectModel(ModelChoice? next) {
    model = next;
    _notify();
  }

  void addAttachment(DraftAttachment attachment) {
    if (sending || attachments.any((item) => item.path == attachment.path)) {
      return;
    }
    attachments.add(attachment);
    _notify();
  }

  void removeAttachment(DraftAttachment attachment) {
    if (!sending && attachments.remove(attachment)) _notify();
  }

  Future<AgentResponse?> send(String text, {Json? voiceInput}) async {
    if (!ready || sending || loading || (text.isEmpty && attachments.isEmpty)) {
      return null;
    }
    final api = _api!;
    final currentChannel = channel?['slug'] as String?;
    final selection = model;
    final draft = voiceInput == null
        ? attachments.toList()
        : <DraftAttachment>[];
    final uploadIds = <String>[];
    final content = text.isEmpty ? 'Veja os arquivos anexados.' : text;
    sending = true;
    error = null;
    status = draft.isEmpty ? 'Pensando…' : 'Enviando anexos…';
    _notify();
    CoreTurn? turn;
    try {
      for (final item in draft) {
        uploadIds.add(
          await api.upload(
            item.path,
            item.name,
            currentChannel == null ? sessionId : null,
          ),
        );
      }
      if (_disposed) return null;
      turn = _grpc!.send(
        text: content,
        deviceId: account!.deviceId,
        account: account!,
        sessionId: sessionId,
        channel: currentChannel,
        attachments: uploadIds,
        model: selection?.id,
        provider: selection?.provider,
        voiceInput: voiceInput,
      );
      _turn = turn;
      attachments.removeWhere(draft.contains);
      messages.add(
        ChatMessage(
          'user',
          content,
          at: DateTime.now(),
          files: [
            for (var i = 0; i < draft.length; i++)
              ChatFile(uploadIds[i], draft[i].name),
          ],
        ),
      );
      status = 'Pensando…';
      _notify();
      await for (final event in turn.events) {
        if (_disposed || turn.cancelled) return null;
        if (currentChannel == null &&
            event.sessionId.isNotEmpty &&
            event.sessionId != sessionId) {
          sessionId = event.sessionId;
        }
        if (event.hasError()) {
          throw CoreException(event.error.error);
        } else if (event.hasThinking()) {
          status = 'Pensando…';
        } else if (event.hasToolRequest() || event.hasCommandRequest()) {
          turn.decline(event);
        } else if (event.hasResponse()) {
          final response = event.response;
          if (response.message.isNotEmpty || response.files.isNotEmpty) {
            messages.add(
              ChatMessage(
                'assistant',
                response.message,
                at: DateTime.now(),
                files: [
                  for (final file in response.files)
                    ChatFile(file.id, file.name),
                ],
              ),
            );
          }
          _notify();
          if (response.isFinal) {
            if (model == selection) model = null;
            if (currentChannel == null) {
              await config.prefs.setString(_sessionKey, sessionId);
            } else {
              await refreshBlocks();
            }
            unawaited(refreshDirectory());
            return response;
          }
        }
      }
      if (!turn.cancelled) {
        throw const CoreException('A conexão foi encerrada antes da resposta.');
      }
    } catch (e) {
      if (turn?.cancelled != true) error = plainError(e);
    } finally {
      await turn?.close();
      if (identical(_turn, turn)) _turn = null;
      sending = false;
      status = null;
      _notify();
    }
    return null;
  }

  Future<void> stop() async => _turn?.close(cancel: true);
  bool get canStop => _turn != null;

  Future<Uri> fileUrl(String id) async {
    final url = await _api!.downloadUrl(id);
    return server.http('').resolve(url);
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(stop());
    _clearClients();
    super.dispose();
  }
}

String plainError(Object error) {
  if (error is CoreException) return error.message;
  if (error is TimeoutException) return 'O servidor demorou para responder.';
  if (error is GrpcError) {
    if (error.code == StatusCode.unauthenticated ||
        error.code == StatusCode.permissionDenied) {
      return 'Pareamento recusado. Confira as configurações do aparelho.';
    }
    if (error.code == StatusCode.unavailable) {
      return 'Não foi possível conectar ao gRPC do Neo Core.';
    }
  }
  return 'Não foi possível concluir. Confira a conexão e tente novamente.';
}
