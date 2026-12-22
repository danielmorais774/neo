import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:http_parser/http_parser.dart';
import 'package:mime/mime.dart';

import '../config/app_config.dart';
import 'auth_service.dart';

typedef Json = Map<String, dynamic>;

class CoreException implements Exception {
  const CoreException(this.message, [this.status]);
  final String message;
  final int? status;

  @override
  String toString() => message;
}

List<Json> jsonRows(Object? value) =>
    value is List ? value.whereType<Json>().toList() : const [];

class CoreApi {
  CoreApi(this.server, {this.account}) : _client = http.Client();
  final ServerConfig server;
  final DeviceAccount? account;
  final http.Client _client;

  Map<String, String> get _headers => {
    'accept': 'application/json',
    if (account case final account?) 'x-device-token': account.token,
  };

  Future<Json> _request(
    String method,
    String path, {
    Map<String, String>? query,
    Json? body,
  }) async {
    final request = http.Request(method, server.http(path, query))
      ..followRedirects = false
      ..headers.addAll(_headers);
    if (body != null) {
      request.headers['content-type'] = 'application/json';
      request.body = jsonEncode(body);
    }
    return _decode(await _send(request, const Duration(seconds: 15)));
  }

  Future<http.Response> _send(http.BaseRequest request, Duration timeout) =>
      (() async => http.Response.fromStream(
        await _client.send(request),
      ))().timeout(timeout);

  Json _decode(http.Response response) {
    final Object? value;
    try {
      value = jsonDecode(utf8.decode(response.bodyBytes));
    } on FormatException {
      throw CoreException(
        'Resposta inválida do Neo Core (HTTP ${response.statusCode}).',
        response.statusCode,
      );
    }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      final detail = value is Json ? value['detail'] : null;
      final message = detail is Json ? detail['message'] : detail;
      throw CoreException(
        message is String
            ? message
            : 'Neo Core respondeu HTTP ${response.statusCode}.',
        response.statusCode,
      );
    }
    if (value is! Json) {
      throw const CoreException('Resposta inválida do Neo Core.');
    }
    return value;
  }

  Future<DeviceAccount> pair(String code, String deviceId) async {
    final data = await _request(
      'POST',
      '/api/v1/devices/pair',
      body: {
        'code': code,
        'device_id': deviceId,
        'device_type': 'neo-mobile',
        'os_platform': Platform.operatingSystem,
        'os_version': Platform.operatingSystemVersion,
        'display_name': 'Neo Mobile',
        'capabilities': <String, dynamic>{},
      },
    );
    return DeviceAccount(
      token: data['device_token'] as String,
      deviceId: data['device_id'] as String,
      userId: data['user_id'] as String,
      name: (data['display_name'] as String?) ?? 'Neo Mobile',
    );
  }

  Future<void> unpair(String deviceId) => _request(
    'DELETE',
    '/api/v1/devices/mine/$deviceId',
    query: {'token': account!.token},
  );

  Future<Json> catalog() => _request('GET', '/api/v1/desktop/model-catalog');
  Future<List<Json>> sessions(String service) async => jsonRows(
    (await _request(
      'GET',
      '/api/v1/desktop/sessions',
      query: {'service': service, 'limit': '100'},
    ))['sessions'],
  );

  Future<List<Json>> history(String sessionId) async => jsonRows(
    (await _request(
      'GET',
      '/api/v1/desktop/session/$sessionId/history',
    ))['messages'],
  );

  Future<List<Json>> channels() async =>
      jsonRows((await _request('GET', '/api/v1/channels'))['channels']);

  Future<Json> createChannel(String name) =>
      _request('POST', '/api/v1/channels', body: {'name': name});

  Future<List<Json>> blocks(String channel, {String? before}) async => jsonRows(
    (await _request(
      'GET',
      '/api/v1/channels/$channel/blocks',
      query: {
        'limit': '20',
        'messages': '3',
        if (before != null) 'before': before,
      },
    ))['blocks'],
  );

  Future<String> upload(String path, String name, String? sessionId) async {
    final size = await File(path).length();
    final mime = lookupMimeType(name) ?? 'application/octet-stream';
    final request = http.MultipartRequest('POST', server.http('/api/v1/files'))
      ..followRedirects = false
      ..headers.addAll(_headers)
      ..fields.addAll({
        'retention': 'temp',
        'origin': 'upload-mobile',
        if (sessionId != null) 'session_id': sessionId,
      })
      ..files.add(
        await http.MultipartFile.fromPath(
          'file',
          path,
          filename: name,
          contentType: MediaType.parse(mime),
        ),
      );
    final result = _decode(
      await _send(request, Duration(seconds: 120 + size ~/ (1024 * 1024))),
    );
    return result['id'] as String;
  }

  Future<String> downloadUrl(String id) async =>
      (await _request('GET', '/api/v1/files/$id/download-url'))['url']
          as String;

  void close() => _client.close();
}
