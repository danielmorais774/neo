import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:grpc/grpc.dart';

import '../config/app_config.dart';
import '../generated/neo_desktop.pbgrpc.dart';
import 'auth_service.dart';
import 'core_api.dart';

const mobileService = 'neo-mobile';

class NeoCoreGrpcClient {
  NeoCoreGrpcClient(ServerConfig server)
    : _channel = ClientChannel(
        server.host,
        port: server.grpcPort,
        options: ChannelOptions(
          credentials: server.tls
              ? const ChannelCredentials.secure()
              : const ChannelCredentials.insecure(),
          connectionTimeout: const Duration(seconds: 8),
        ),
      );

  final ClientChannel _channel;
  late final _stub = NeoDesktopServiceClient(_channel);

  Future<void> check() async {
    final response = await _stub.healthCheck(
      HealthCheckRequest(),
      options: CallOptions(timeout: const Duration(seconds: 8)),
    );
    if (!response.healthy) {
      throw const CoreException('O Neo Core está indisponível.');
    }
  }

  CoreTurn send({
    required String text,
    required String deviceId,
    required DeviceAccount account,
    required String sessionId,
    required List<String> attachments,
    String? channel,
    String? provider,
    String? model,
    Json? voiceInput,
  }) {
    final requests = StreamController<DesktopMessage>();
    final input = UserInput(
      message: text,
      metadata: {
        'client': mobileService,
        'device_id': deviceId,
        'os_platform': Platform.operatingSystem,
        'os_release': Platform.operatingSystemVersion,
        'client_tools': '[]',
        if (channel != null) 'channel': channel,
        if (provider != null) 'provider': provider,
        if (model != null) 'model': model,
        if (attachments.isNotEmpty) 'attachments': jsonEncode(attachments),
        if (voiceInput != null) ...{
          'mode': 'live',
          'input_source': 'voice',
          if (voiceInput['raw_text'] case final String raw) 'asr_raw': raw,
          if (voiceInput['asr_engine'] case final String engine)
            'asr_engine': engine,
        },
      }.entries,
    );
    requests.add(
      DesktopMessage(
        sessionId: channel == null ? sessionId : '',
        userId: account.userId,
        userInput: input,
      ),
    );
    final response = _stub.executeTask(
      requests.stream,
      options: CallOptions(
        metadata: {'x-device-token': account.token},
        timeout: const Duration(minutes: 30),
      ),
    );
    return CoreTurn(requests, response);
  }

  Future<void> close() => _channel.terminate();
}

class CoreTurn {
  CoreTurn(this._requests, this._response);

  final StreamController<DesktopMessage> _requests;
  final ResponseStream<CoreMessage> _response;
  bool cancelled = false;

  Stream<CoreMessage> get events =>
      _response.timeout(const Duration(minutes: 2));

  void decline(CoreMessage event) {
    if (_requests.isClosed) return;
    if (event.hasToolRequest()) {
      final tool = event.toolRequest;
      _requests.add(
        DesktopMessage(
          sessionId: event.sessionId,
          toolResult: ToolResult(
            toolCallId: tool.toolCallId,
            toolName: tool.toolName,
            success: false,
            error: 'Ferramenta local indisponível neste aparelho.',
          ),
        ),
      );
    }
    if (event.hasCommandRequest()) {
      _requests.add(
        DesktopMessage(
          sessionId: event.sessionId,
          commandApproval: CommandApproval(
            commandId: event.commandRequest.commandId,
            approved: false,
          ),
        ),
      );
    }
  }

  Future<void> close({bool cancel = false}) async {
    if (cancel) cancelled = true;
    await _response.cancel();
    if (!_requests.isClosed) unawaited(_requests.close());
  }
}
