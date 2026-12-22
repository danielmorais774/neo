import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:record/record.dart';

import '../generated/neo_desktop.pb.dart';
import 'core_api.dart';

class LiveVoice {
  LiveVoice(this.base, this.key);

  final Uri base;
  final String? key;
  final AudioRecorder _recorder = AudioRecorder();
  final AudioPlayer _player = AudioPlayer();
  WebSocket? _stt;
  WebSocket? _tts;
  StreamSubscription<Uint8List>? _microphone;
  StreamSubscription<dynamic>? _transcripts;
  bool _closed = false;
  bool paused = false;

  Uri _endpoint(String path, {Map<String, String>? query}) => base.replace(
    path: '${base.path.replaceFirst(RegExp(r'/$'), '')}/ws/$path',
    queryParameters: query,
  );

  Future<void> start({
    required void Function(Json) onTranscript,
    required void Function(String) onStatus,
  }) async {
    if (!await _recorder.hasPermission()) {
      throw const CoreException('Permita o microfone para usar o Live.');
    }
    if (_closed) return;
    final socket = await _connect(
      _endpoint(
        'panel',
        query: {if (key != null && key!.isNotEmpty) 'api_key': key!},
      ),
    );
    if (_closed) {
      await socket.close();
      return;
    }
    _stt = socket;
    _transcripts = socket.listen(
      (event) {
        if (_closed || paused || event is! String) return;
        final data = _decode(event);
        if (data == null) return;
        if (data['type'] == 'partial' || data['type'] == 'final') {
          onTranscript(data);
        }
      },
      onError: (Object _) {
        if (!_closed) onStatus('A conexão com o Neo Voice foi interrompida.');
      },
      onDone: () {
        if (!_closed) {
          unawaited(_endCapture());
          onStatus(
            socket.closeCode == 4401
                ? 'Chave do Neo Voice inválida.'
                : 'Neo Voice desconectado.',
          );
        }
      },
    );

    final audio = await _recorder.startStream(
      const RecordConfig(
        encoder: AudioEncoder.pcm16bits,
        sampleRate: 16000,
        numChannels: 1,
        echoCancel: true,
        noiseSuppress: true,
        streamBufferSize: 640,
      ),
    );
    if (_closed) return;
    _microphone = audio.listen(
      (pcm) {
        if (!paused && !_closed && socket.readyState == WebSocket.open) {
          socket.add(pcm);
        }
      },
      onError: (Object _) {
        if (!_closed) onStatus('Falha na captura do microfone.');
      },
    );
  }

  Future<void> speak(AgentResponse response) async {
    if (response.segments.isNotEmpty) {
      for (final segment in response.segments) {
        if (_closed) return;
        await _speech(
          segment.text,
          segment.hasVoice() ? segment.voice : response.voice,
        );
      }
    } else {
      await _speech(response.message, response.voice);
    }
  }

  Future<void> _speech(String text, VoiceSettings voice) async {
    if (_closed || text.trim().isEmpty) return;
    final socket = await _connect(_endpoint('tts'));
    if (_closed) {
      await socket.close();
      return;
    }
    _tts = socket;
    var sampleRate = 24000;
    final pcm = BytesBuilder(copy: false);
    var complete = false;
    try {
      socket.add(
        jsonEncode({
          'text': text,
          'backend': voice.engine.isEmpty ? 'coqui' : voice.engine,
          if (voice.voice.isNotEmpty) 'voice': voice.voice,
          if (voice.language.isNotEmpty) 'language': voice.language,
        }),
      );
      await for (final event in socket.timeout(const Duration(seconds: 45))) {
        if (_closed) return;
        if (event is List<int>) {
          pcm.add(event);
        } else if (event is String) {
          final data = _decode(event);
          if (data == null) continue;
          if (data['sr'] case final int sr when pcm.isEmpty) sampleRate = sr;
          if (data['type'] == 'error') {
            throw CoreException(
              data['error'] as String? ?? 'Falha na síntese de voz.',
            );
          }
          if (data['type'] == 'done') {
            complete = true;
            break;
          }
        }
      }
    } finally {
      _tts = null;
      unawaited(socket.close());
    }
    if (_closed) return;
    if (!complete || pcm.isEmpty) {
      throw const CoreException('O Neo Voice não entregou o áudio.');
    }
    final ended = _player.onPlayerComplete.first.timeout(
      const Duration(minutes: 3),
    );
    await Future.wait([
      ended,
      _player.play(
        BytesSource(_wav(pcm.takeBytes(), sampleRate), mimeType: 'audio/wav'),
      ),
    ], eagerError: true);
  }

  Future<void> _endCapture() async {
    final microphone = _microphone;
    _microphone = null;
    await microphone?.cancel();
    if (await _recorder.isRecording()) await _recorder.stop();
  }

  Future<void> close() async {
    if (_closed) return;
    _closed = true;
    await Future.wait([
      _endCapture().whenComplete(_recorder.dispose),
      _player.dispose(),
      if (_transcripts case final transcripts?) transcripts.cancel(),
      if (_stt case final stt?) stt.close().then((_) {}),
      if (_tts case final tts?) tts.close().then((_) {}),
    ]);
  }

  static Future<WebSocket> _connect(Uri uri) {
    final connection = WebSocket.connect(uri.toString());
    return connection.timeout(
      const Duration(seconds: 12),
      onTimeout: () {
        unawaited(
          connection
              .then((socket) => socket.close())
              .then<void>((_) {}, onError: (Object _) {}),
        );
        throw TimeoutException('Neo Voice');
      },
    );
  }

  static Json? _decode(String text) {
    try {
      final data = jsonDecode(text);
      return data is Json ? data : null;
    } on FormatException {
      return null;
    }
  }

  static Uint8List _wav(Uint8List pcm, int sampleRate) {
    final header = ByteData(44);
    void tag(int offset, String value) {
      for (var i = 0; i < value.length; i++) {
        header.setUint8(offset + i, value.codeUnitAt(i));
      }
    }

    tag(0, 'RIFF');
    header.setUint32(4, 36 + pcm.length, Endian.little);
    tag(8, 'WAVEfmt ');
    header.setUint32(16, 16, Endian.little);
    header.setUint16(20, 1, Endian.little);
    header.setUint16(22, 1, Endian.little);
    header.setUint32(24, sampleRate, Endian.little);
    header.setUint32(28, sampleRate * 2, Endian.little);
    header.setUint16(32, 2, Endian.little);
    header.setUint16(34, 16, Endian.little);
    tag(36, 'data');
    header.setUint32(40, pcm.length, Endian.little);
    return Uint8List.fromList([...header.buffer.asUint8List(), ...pcm]);
  }
}
