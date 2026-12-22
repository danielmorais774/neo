import 'dart:convert';
import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:grpc/grpc.dart';
import 'package:neo_mobile/config/app_config.dart';
import 'package:neo_mobile/generated/neo_desktop.pbgrpc.dart';
import 'package:neo_mobile/providers/chat_provider.dart';
import 'package:neo_mobile/services/auth_service.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  test(
    'pareia, envia no chat e no canal, recarrega e baixa anexos pelo contrato do Core',
    () async {
      SharedPreferences.setMockInitialValues({});
      FlutterSecureStorage.setMockInitialValues({});
      final prefs = await SharedPreferences.getInstance();
      final core = _Core();
      final grpc = Server.create(
        services: [core],
        codecRegistry: CodecRegistry(codecs: const []),
      );
      await grpc.serve(address: InternetAddress.loopbackIPv4, port: 0);
      addTearDown(grpc.shutdown);
      final http = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() => http.close(force: true));
      String? device;
      var refreshedBlocks = 0;
      var upload = '';
      http.listen((request) async {
        final path = request.uri.path;
        Object body = {};
        if (path == '/api/v1/devices/pair') {
          final fields =
              jsonDecode(await utf8.decoder.bind(request).join()) as Map;
          expect(fields['code'], '123456');
          expect(fields['os_platform'], isNotEmpty);
          device = fields['device_id'] as String;
          body = {
            'device_token': 'mock-device-token',
            'device_id': device,
            'user_id': _user,
            'display_name': 'Telefone',
          };
        } else if (path.endsWith('/model-catalog')) {
          body = {
            'providers': [
              {
                'name': 'example',
                'models': [
                  {'id': 'test-model', 'label': 'Modelo'},
                ],
              },
            ],
          };
        } else {
          expect(request.headers.value('x-device-token'), 'mock-device-token');
          if (path.endsWith('/channels')) {
            body = {
              'channels': [
                {'slug': 'geral', 'name': 'Geral'},
              ],
            };
          } else if (path.endsWith('/blocks')) {
            refreshedBlocks++;
            body = {'blocks': []};
          } else if (path.endsWith('/sessions')) {
            expect(
              request.uri.queryParameters['service'],
              anyOf('neo-mobile', 'neo-desktop-tauri'),
            );
            body = {'sessions': []};
          } else if (path.endsWith('/history')) {
            body = {
              'messages': [
                {
                  'role': 'assistant',
                  'content': 'Histórico',
                  'timestamp': '2026-12-04T10:00:00',
                },
              ],
            };
          } else if (path.endsWith('/files')) {
            upload = await utf8.decoder.bind(request).join();
            body = {'id': 'file-1', 'name': 'teste.txt'};
          } else if (path.endsWith('/download-url')) {
            body = {'url': '/download?signature=mock'};
          } else if (path.contains('/devices/mine/')) {
            expect(request.method, 'DELETE');
            expect(request.uri.queryParameters['token'], 'mock-device-token');
          } else {
            request.response.statusCode = 404;
          }
        }
        request.response.headers.contentType = ContentType.json;
        request.response.write(jsonEncode(body));
        await request.response.close();
      });

      final config = AppConfig(prefs);
      final server = ServerConfig(
        host: InternetAddress.loopbackIPv4.address,
        httpPort: http.port,
        grpcPort: grpc.port!,
        tls: false,
        voice: null,
      );
      await config.save(server);
      final auth = AuthService(prefs);
      final pairing = ChatProvider(config, auth);
      addTearDown(pairing.dispose);
      await pairing.test(server);
      await pairing.pair('123456');
      await prefs.remove('paired_device_id');
      final chat = ChatProvider(config, auth);
      addTearDown(chat.dispose);
      await chat.initialize();
      expect(chat.ready, isTrue);
      expect(chat.account?.userId, _user);
      expect(
        prefs.getKeys().any((key) => prefs.get(key) == 'mock-device-token'),
        isFalse,
      );

      final fixture = await Directory.systemTemp.createTemp(
        'neo-mobile-attachment-',
      );
      addTearDown(() => fixture.delete(recursive: true));
      final attachment = await File(
        '${fixture.path}/teste.txt',
      ).writeAsString('conteúdo do anexo');
      final id = chat.sessionId;
      chat.addAttachment(DraftAttachment(attachment.path, 'teste.txt'));
      chat.selectModel(chat.models.single);
      await chat.send('Olá');
      expect(upload, contains('conteúdo do anexo'));
      expect(upload, contains(id));
      expect(core.inputs.first.sessionId, id);
      expect(core.inputs.first.userId, _user);
      expect(
        core.inputs.first.userInput.metadata,
        containsPair('device_id', device),
      );
      expect(
        core.inputs.first.userInput.metadata,
        containsPair('attachments', '["file-1"]'),
      );
      expect(
        core.inputs.first.userInput.metadata,
        containsPair('model', 'test-model'),
      );
      expect(chat.messages.last.text, 'Resposta');
      expect(chat.attachments, isEmpty);
      expect(chat.model, isNull);
      expect((await chat.fileUrl('file-1')).path, '/download');

      await chat.openSession(id);
      expect(chat.messages.single.text, 'Histórico');
      await chat.openChannel(chat.channels.single);
      await chat.send(
        'Olá, Geral',
        voiceInput: {'raw_text': 'ola geral', 'asr_engine': 'teste'},
      );
      expect(core.inputs.last.sessionId, isEmpty);
      expect(
        core.inputs.last.userInput.metadata,
        containsPair('channel', 'geral'),
      );
      expect(core.inputs.last.userInput.metadata, containsPair('mode', 'live'));
      expect(
        core.inputs.last.userInput.metadata,
        containsPair('asr_raw', 'ola geral'),
      );
      expect(refreshedBlocks, 2);
      expect(chat.sessionId, id);
      await chat.unpair();
      expect(await auth.account(server.authority), isNull);
      expect(chat.ready, isFalse);
    },
  );
}

const _user = '93fd868f-ba8b-45f2-b614-2512ea74771c';

class _Core extends NeoDesktopServiceBase {
  final inputs = <DesktopMessage>[];

  @override
  Future<HealthCheckResponse> healthCheck(
    ServiceCall call,
    HealthCheckRequest request,
  ) async => HealthCheckResponse(healthy: true);

  @override
  Stream<CoreMessage> executeTask(
    ServiceCall call,
    Stream<DesktopMessage> requests,
  ) async* {
    expect(call.clientMetadata?['x-device-token'], 'mock-device-token');
    await for (final request in requests) {
      inputs.add(request);
      final id = request.sessionId.isEmpty
          ? '8ae2b50f-66ce-4346-98a7-712c6ff929e2'
          : request.sessionId;
      yield CoreMessage(
        sessionId: id,
        thinking: AgentThinking(message: 'Processando'),
      );
      yield CoreMessage(
        sessionId: id,
        response: AgentResponse(message: 'Resposta', isFinal: true),
      );
      return;
    }
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
